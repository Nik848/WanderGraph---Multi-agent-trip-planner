import os
import certifi
from dotenv import load_dotenv

load_dotenv()
os.environ["SSL_CERT_FILE"] = certifi.where()
os.environ["REQUESTS_CA_BUNDLE"] = certifi.where()

from datetime import datetime, timedelta, timezone
from typing import Any, TypedDict, Annotated
import operator
import re
import time
import uuid
import asyncio
import json

try:
    from zoneinfo import ZoneInfo
    IST_TZ = ZoneInfo("Asia/Kolkata")
except Exception:
    # India does not observe DST; IST is always UTC+05:30
    IST_TZ = timezone(timedelta(hours=5, minutes=30), name="IST")

DEFAULT_ORIGIN_CITY = "Delhi"
DEFAULT_ORIGIN_COUNTRY = "India"
DEFAULT_ORIGIN_IATA = "DEL"
DEFAULT_ORIGIN = f"{DEFAULT_ORIGIN_CITY}, {DEFAULT_ORIGIN_COUNTRY} ({DEFAULT_ORIGIN_IATA})"
DEFAULT_CURRENCY = "INR (₹)"


def get_current_time_context() -> dict[str, str]:
    now = datetime.now(IST_TZ)
    next_days = [
        (now + timedelta(days=i)).strftime("%A, %d %B %Y")
        for i in range(1, 8)
    ]
    return {
        "iso": now.isoformat(timespec="seconds"),
        "date": now.strftime("%d %B %Y"),
        "day": now.strftime("%A"),
        "time": now.strftime("%I:%M %p"),
        "year": str(now.year),
        "formatted": now.strftime("%A, %d %B %Y, %I:%M %p IST (UTC+05:30)"),
        "upcoming_calendar": "; ".join(
            f"Day +{i}: {d}" for i, d in enumerate(next_days, 1)
        ),
    }
import psycopg
from psycopg.rows import dict_row
from langgraph.graph import StateGraph, START, END
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.types import Command, interrupt
from langchain_core.messages import (
    AnyMessage,
    HumanMessage,
    AIMessage,
    SystemMessage,
)
from langchain_groq import ChatGroq


from mcp_client import (
    tavily_mcp_search,
    aviation_mcp_call,
    extract_destination,
    forecast_mcp_search,
    weather_mcp_search,
)


def get_database_url():
    database_url = os.getenv("DATABASE_URL")

    if not database_url:
        raise ValueError(
            "DATABASE_URL is missing. "
            "Please add your Render PostgreSQL External Database URL to .env"
        )

    if "sslmode=" not in database_url:
        separator = "&" if "?" in database_url else "?"
        database_url = f"{database_url}{separator}sslmode=require"

    return database_url


GROQ_API_KEY = os.getenv("GROQ_API_KEY")

if not GROQ_API_KEY:
    raise ValueError("GROQ_API_KEY is missing. Please add it to your .env file.")

# =========================
# LLM - original model kept
# =========================
llm = ChatGroq(
    model="openai/gpt-oss-120b",
    api_key=GROQ_API_KEY,
    temperature=0.2,
    max_tokens=4000,
    reasoning_effort="low",
)

# =========================
# State - original fields kept, new control fields added
# =========================
class TravelState(TypedDict, total=False):
    messages: Annotated[list[AnyMessage], operator.add]
    user_query: str
    current_datetime: str
    upcoming_calendar: str
    default_origin: str
    default_currency: str

    # Supervisor + guardrail state
    guardrail_allowed: bool
    guardrail_reason: str
    selected_agents: list[str]
    agents_to_run: list[str]
    trip_constraints: dict[str, Any]
    supervisor_reasoning: str

    # Original specialist results
    flight_results: str
    hotel_results: str
    weather_results: str
    itinerary: str

    # New budget + HITL state
    budget_results: str
    approval_request: str
    approved: bool
    human_feedback: str
    revision_count: int
    revision_history: list[str]
    re_run_mode: bool
    final_response: str

    llm_calls: int


# =========================
# Shared helpers
# =========================
KNOWN_AGENTS = {
    "flight_agent",
    "hotel_agent",
    "weather_agent",
    "budget_agent",
    "itinerary_agent",
}

AGENT_ORDER = [
    "flight_agent",
    "hotel_agent",
    "weather_agent",
    "budget_agent",
    "itinerary_agent",
]


def _compact_text(value: object, max_chars: int = 1800) -> str:
    text = str(value or "").strip()
    if len(text) <= max_chars:
        return text
    return text[:max_chars].rsplit(" ", 1)[0] + "\n...[truncated]"


def _invoke_llm(messages, max_retries: int = 2):
    """Invoke Groq LLM with automatic backoff on transient 429 TPM limits."""
    for attempt in range(max_retries + 1):
        try:
            response = llm.invoke(messages)
            finish_reason = (getattr(response, "response_metadata", {}) or {}).get("finish_reason")
            if finish_reason == "length":
                print("WARNING: LLM response reached max_tokens limit and may be truncated.")
            return response
        except Exception as exc:
            err_text = str(exc)
            is_rate_limit = "429" in err_text or "rate_limit" in err_text.lower()
            is_too_large = "413" in err_text
            if is_too_large or not is_rate_limit or attempt >= max_retries:
                raise
            match = re.search(r"try again in\s+([0-9.]+)s", err_text, re.IGNORECASE)
            wait_seconds = min(float(match.group(1)) + 1.0, 25.0) if match else 10.0
            print(f"Groq TPM rate limit hit; retrying in {wait_seconds:.1f}s...")
            time.sleep(wait_seconds)


def _llm_text(system_prompt: str, user_prompt: str) -> str:
    response = _invoke_llm(
        [
            SystemMessage(content=system_prompt),
            HumanMessage(content=user_prompt),
        ]
    )
    return str(response.content)


def _json_from_llm(text: str) -> dict[str, Any]:
    """Extract the first complete JSON object returned by the model."""
    start = text.find("{")
    end = text.rfind("}")

    if start == -1 or end == -1 or end < start:
        raise ValueError("The model did not return a JSON object.")

    return json.loads(text[start : end + 1])


def _empty_constraints() -> dict[str, Any]:
    return {
        "destination": "",
        "origin": "",
        "travel_dates": "",
        "duration": "",
        "travelers": "",
        "budget": "",
        "currency": "",
        "travel_style": "",
        "special_preferences": [],
    }


def _apply_default_constraints(constraints: dict[str, Any]) -> dict[str, Any]:
    """Ensure origin defaults to Delhi, India (DEL) and currency to INR (₹)."""
    merged = _empty_constraints()
    if isinstance(constraints, dict):
        merged.update(constraints)

    # Support legacy "dates" key if provided in older saved checkpoints
    if not str(merged.get("travel_dates") or "").strip() and str(merged.get("dates") or "").strip():
        merged["travel_dates"] = str(merged["dates"]).strip()
    merged.pop("dates", None)

    if merged.get("travelers") is None:
        merged["travelers"] = ""
    else:
        merged["travelers"] = str(merged["travelers"]).strip()

    if not str(merged.get("origin") or "").strip():
        merged["origin"] = DEFAULT_ORIGIN

    if not str(merged.get("currency") or "").strip():
        merged["currency"] = DEFAULT_CURRENCY

    return merged


def _effective_query(state: TravelState) -> str:
    """Combine original query with any revision feedback so specialists refresh accurately."""
    base = str(state.get("user_query") or "").strip()
    feedback = str(state.get("human_feedback") or "").strip()
    if state.get("revision_count", 0) > 0 and feedback:
        return f"{base}\n\nRequested revision: {feedback}"
    return base


# =========================
# Supervisor Agent + Input Guardrail
# =========================
def supervisor_agent(state: TravelState):
    query = state["user_query"]
    is_revision = bool(state.get("re_run_mode", False))
    feedback = str(state.get("human_feedback") or "").strip()
    revision_history = list(state.get("revision_history") or [])
    prev_constraints = _apply_default_constraints(state.get("trip_constraints", {}))
    prev_selected = [
        name for name in AGENT_ORDER
        if name in (state.get("selected_agents") or [])
    ]
    time_ctx = get_current_time_context()
    current_dt = state.get("current_datetime") or time_ctx["formatted"]
    upcoming_cal = state.get("upcoming_calendar") or time_ctx["upcoming_calendar"]
    llm_calls = state.get("llm_calls", 0)

    if is_revision:
        allowed = True
        guardrail_reason = "Revision of an active travel request."
    else:
        guardrail_prompt = f"""
Determine whether the following request belongs to travel planning or travel
information. Valid requests can include destinations, flights, hotels, weather,
budgets, visas, transportation, sightseeing, food, packing, or itineraries.

Block clearly unrelated requests and requests asking for harmful or illegal
instructions. Do not block a valid travel request merely because some details
are missing.

Return strict JSON only:
{{
  "allowed": true,
  "reason": ""
}}

User request:
{query}
"""

        # Fail open on parser/model errors so a temporary JSON-format issue does not
        # break the original travel-planning behavior.
        try:
            guardrail_raw = _llm_text(
                "You are the input guardrail for a travel-planning application. "
                "Return strict JSON only.",
                guardrail_prompt,
            )
            guardrail_result = _json_from_llm(guardrail_raw)
            allowed = bool(guardrail_result.get("allowed", True))
            guardrail_reason = str(guardrail_result.get("reason", "")).strip()
            llm_calls += 1
        except Exception as exc:
            print(f"Guardrail fallback used: {exc}")
            allowed = True
            guardrail_reason = "Guardrail validation fallback allowed the request."

        if not allowed:
            reason = guardrail_reason or (
                "WanderGraph can only help with travel-planning requests. "
                "Please ask about a destination, flight, hotel, weather, budget, "
                "or itinerary."
            )
            return {
                "guardrail_allowed": False,
                "guardrail_reason": reason,
                "selected_agents": [],
                "agents_to_run": [],
                "trip_constraints": _empty_constraints(),
                "supervisor_reasoning": reason,
                "final_response": reason,
                "re_run_mode": False,
                "messages": [AIMessage(content=f"Guardrail blocked request: {reason}")],
                "llm_calls": llm_calls,
            }

    if is_revision:
        revision_context = f"""
THIS IS A REVISION ROUND (Revision #{state.get('revision_count', 1)}).
Previous constraints: {json.dumps(prev_constraints)}
Previously completed specialist agents: {prev_selected}
Revision history: {json.dumps(revision_history)}
Latest user revision feedback: {feedback}

REVISION ROUTING RULES:
- Merge the user's latest feedback into trip_constraints (keep prior values unless the feedback changes or adds them).
- Select ONLY the specialist agents that are NEWLY required or directly affected by the feedback:
  * If feedback adds/changes a budget, price limit, traveler count, or cost focus -> include "budget_agent"
  * If feedback changes origin, destination, flights, airlines, traveler count, or travel_dates -> include "flight_agent"
  * If feedback changes hotel tier, stay preferences, neighborhood, traveler count, travel_dates, or destination -> include "hotel_agent"
  * If feedback asks about weather/season or changes destination/travel_dates -> include "weather_agent"
  * ALWAYS include "itinerary_agent"
- If a specialist was never run before and is now relevant, you MUST include it so the research results update!
"""
    else:
        revision_context = ""

    supervisor_prompt = f"""
You are the supervisor of a multi-agent travel-planning system for travelers based in {DEFAULT_ORIGIN_CITY}, {DEFAULT_ORIGIN_COUNTRY}.

VERIFIED CONTEXT:
- Current Date, Day & Time: {current_dt}
- Verified Next 7 Days Calendar: {upcoming_cal}
- Default Origin (when NOT specified by the user): {DEFAULT_ORIGIN}
- Default Currency (when NOT specified by the user): {DEFAULT_CURRENCY}
{revision_context}
Choose only the specialist agents needed for this step.

Available agents:
- flight_agent: flights, airports, airlines, routes, airfare, or booking advice
- hotel_agent: hotels, accommodation, neighborhoods, or places to stay
- weather_agent: weather, climate, season, forecast, or packing advice
- budget_agent: cost, affordability, price limits, or budget feasibility
- itinerary_agent: creates the integrated travel plan and must always be included

Extraction rules:
- If the user does NOT explicitly mention a departure city or country, set "origin" to "{DEFAULT_ORIGIN}".
- If the user mentions a budget or amount without specifying a currency (e.g. "under 2 lakhs", "1 lakh", "50k", "1,50,000"), assume {DEFAULT_CURRENCY} (Indian Rupees ONLY; 1 lakh = ₹1,00,000; 1 crore = ₹1,00,00,000) and set "currency" to "{DEFAULT_CURRENCY}".
- Only use a different origin or currency if the user explicitly wrote one.
- Extract "travel_dates" whenever explicit or relative dates are given (e.g. "2027-01-15 to 2027-01-20", "10 Apr - 15 Apr 2027", "this weekend", "next month"); leave "" if unspecified.
- Extract "travelers" as a count string when mentioned (e.g. "2", "4", "1" for solo); leave "" if unspecified.

Return strict JSON only using this schema:
{{
  "selected_agents": ["flight_agent", "hotel_agent", "weather_agent", "budget_agent", "itinerary_agent"],
  "trip_constraints": {{
    "destination": "",
    "origin": "{DEFAULT_ORIGIN}",
    "travel_dates": "",
    "duration": "",
    "travelers": "",
    "budget": "",
    "currency": "{DEFAULT_CURRENCY}",
    "travel_style": "",
    "special_preferences": []
  }},
  "reasoning": ""
}}

Original user request:
{query}
"""

    try:
        supervisor_raw = _llm_text(
            "You route work to travel specialist agents. Return strict JSON only.",
            supervisor_prompt,
        )
        parsed = _json_from_llm(supervisor_raw)
        requested_agents = parsed.get("selected_agents", [])
        agents_to_run = [
            name for name in AGENT_ORDER
            if name in requested_agents and name in KNOWN_AGENTS
        ]

        # The itinerary agent integrates whichever specialist results were selected.
        if "itinerary_agent" not in agents_to_run:
            agents_to_run.append("itinerary_agent")

        merged_raw = prev_constraints.copy() if is_revision else {}
        parsed_constraints = parsed.get("trip_constraints", {})
        if isinstance(parsed_constraints, dict):
            for k, v in parsed_constraints.items():
                if v not in ("", None, []):
                    merged_raw[k] = v
                elif k not in merged_raw:
                    merged_raw[k] = v
        constraints = _apply_default_constraints(merged_raw)

        reasoning = str(parsed.get("reasoning", "")).strip()
        llm_calls += 1
    except Exception as exc:
        print(f"Supervisor fallback used: {exc}")
        # Safe fallback: run all specialists so updated constraints are covered.
        agents_to_run = AGENT_ORDER.copy()
        constraints = prev_constraints if is_revision else _apply_default_constraints({})
        reasoning = (
            "Supervisor parsing failed, so the full travel workflow was selected "
            f"with defaults ({DEFAULT_ORIGIN}, {DEFAULT_CURRENCY})."
        )

    # Preserve previously selected specialists in the UI summary across revisions.
    combined_selected = [
        name for name in AGENT_ORDER
        if name in agents_to_run or (is_revision and name in prev_selected)
    ]

    return {
        "guardrail_allowed": True,
        "guardrail_reason": guardrail_reason,
        "selected_agents": combined_selected,
        "agents_to_run": agents_to_run,
        "trip_constraints": constraints,
        "supervisor_reasoning": reasoning,
        "re_run_mode": False,
        "messages": [
            AIMessage(
                content=(
                    f"Supervisor re-planned specialists for revision #{state.get('revision_count', 1)}."
                    if is_revision
                    else "Supervisor created the agent plan."
                )
            )
        ],
        "llm_calls": llm_calls,
    }


# =========================
# Guardrail blocked response
# =========================
def guardrail_blocked_agent(state: TravelState):
    reason = state.get("final_response") or state.get("guardrail_reason") or (
        "This request was blocked by the travel input guardrail."
    )
    return {
        "final_response": reason,
        "messages": [AIMessage(content=reason)],
    }


# =========================
# Flight Agent - original behavior kept
# =========================
FLIGHT_AGENT_PROMPT = """
You are a travel flight expert for travelers departing from {origin}.

VERIFIED CONTEXT (never override or guess):
- Current Date, Day & Time: {current_datetime}
- Verified Next 7 Days Calendar: {upcoming_calendar}
- Default Origin (unless the user explicitly wrote another city/country): {default_origin}
- Default Currency (unless the user explicitly wrote another currency): {default_currency}
- Travel Dates: {travel_dates}
- Travelers: {travelers}

User Query:
{query}

Airport Information (from tool):
{airport_data}

Airline Information (from tool):
{airline_data}

Generate:
1. Departure airport (use {origin}; if the user did not specify an origin, ALWAYS assume {default_origin} — never Bangladesh/Dhaka/US)
2. Arrival airport
3. Airlines commonly serving this route (if the API returned an error or restricted access, state that clearly; do NOT fabricate flight numbers, terminals, gates, or exact schedules)
4. Typical flight duration
5. Estimated airfare range in {currency} (clearly labeled as approximate estimate; note per-person and total estimate for {travelers} when applicable)
6. Peak season pricing warning aligned with {current_datetime} and {travel_dates}
7. Booking advice

Return concise, fact-grounded travel guidance with clean Markdown formatting.
"""


def flight_agent(state: TravelState):
    print("\nINSIDE FLIGHT AGENT\n")
    query = _effective_query(state)
    time_ctx = get_current_time_context()
    current_dt = state.get("current_datetime") or time_ctx["formatted"]
    upcoming_cal = state.get("upcoming_calendar") or time_ctx["upcoming_calendar"]
    constraints = _apply_default_constraints(state.get("trip_constraints", {}))
    origin = constraints.get("origin") or DEFAULT_ORIGIN
    currency = constraints.get("currency") or DEFAULT_CURRENCY
    travel_dates = constraints.get("travel_dates") or "Not specified"
    travelers = constraints.get("travelers") or "Not specified (assume 1 traveler)"

    try:
        airports = asyncio.run(aviation_mcp_call("list_airports"))
        airlines = asyncio.run(aviation_mcp_call("list_airlines"))

        print("\nAIRPORTS:", airports)
        print("\nAIRLINES:", airlines)

        prompt = FLIGHT_AGENT_PROMPT.format(
            origin=origin,
            currency=currency,
            current_datetime=current_dt,
            upcoming_calendar=upcoming_cal,
            default_origin=DEFAULT_ORIGIN,
            default_currency=DEFAULT_CURRENCY,
            travel_dates=travel_dates,
            travelers=travelers,
            query=query,
            airport_data=str(airports)[:2500],
            airline_data=str(airlines)[:2500],
        )

        response = _invoke_llm(
            [
                SystemMessage(
                    content=(
                        "You are an expert, fact-grounded travel flight planner. "
                        f"Today is {current_dt}. Default origin is {DEFAULT_ORIGIN}. "
                        f"Default currency is {DEFAULT_CURRENCY} only."
                    )
                ),
                HumanMessage(content=prompt),
            ]
        )
        flight_data = response.content
    except Exception as exc:
        flight_data = f"Flight information unavailable: {exc}"

    return {
        "flight_results": flight_data,
        "messages": [AIMessage(content="Flight recommendations generated")],
        "llm_calls": state.get("llm_calls", 0) + 1,
    }


# =========================
# Hotel Agent - original behavior kept
# =========================
def hotel_agent(state: TravelState):
    time_ctx = get_current_time_context()
    constraints = _apply_default_constraints(state.get("trip_constraints", {}))
    destination = constraints.get("destination") or state["user_query"]
    style = str(constraints.get("travel_style") or "").strip()
    budget = str(constraints.get("budget") or "").strip()
    travel_dates = str(constraints.get("travel_dates") or "").strip()
    travelers = str(constraints.get("travelers") or "").strip()
    extras = " ".join(
        part for part in (
            style,
            f"for {travelers} guests" if travelers else "",
            f"budget {budget}" if budget else "",
            travel_dates or time_ctx["year"],
        )
        if part
    )
    query = f"Best hotels in {destination} {extras}".replace("  ", " ").strip()

    try:
        hotel_results = asyncio.run(
            tavily_mcp_search(query)
        )

    except Exception as exc:
        print(
            f"HOTEL AGENT MCP ERROR: "
            f"{type(exc).__name__}: {exc}",
            flush=True,
        )

        hotel_results = (
            "Live hotel search is temporarily unavailable. "
            "Provide general accommodation and neighborhood "
            "guidance based on the destination and clearly "
            "label it as non-live advice."
        )

    return {
        "hotel_results": hotel_results,
        "messages": [
            AIMessage(
                content="Hotel information processed."
            )
        ],
        "llm_calls": (
            state.get("llm_calls", 0) + 1
        ),
    }


# =========================
# Weather Agent - original behavior kept
# =========================
def weather_agent(state: TravelState):
    city = ""
    try:
        constraints = _apply_default_constraints(state.get("trip_constraints", {}))
        city = str(constraints.get("destination") or "").strip() or extract_destination(
            _effective_query(state)
        )
        if not city:
            raise ValueError("Could not determine destination city.")

        weather_data = asyncio.run(
            weather_mcp_search(city)
        )

        forecast_data = asyncio.run(
            forecast_mcp_search(city)
        )

        travel_dates = str(constraints.get("travel_dates") or "").strip()
        dates_line = f"\nTravel Dates Requested: {travel_dates}" if travel_dates else ""
        weather_results = f"""
Destination: {city}{dates_line}

Current Weather:
{weather_data}

Forecast:
{forecast_data}
""".strip()

    except Exception as exc:
        print(
            f"WEATHER AGENT MCP ERROR: "
            f"{type(exc).__name__}: {exc}",
            flush=True,
        )

        weather_results = (
            f"Live weather information for {city or 'the destination'} "
            "is temporarily unavailable. Give general "
            "seasonal guidance and advise the traveler "
            "to verify the forecast before departure."
        )

    return {
        "weather_results": weather_results,
        "messages": [
            AIMessage(
                content="Weather information processed."
            )
        ],
    }


# =========================
# Budget Agent - new specialist
# =========================
def budget_agent(state: TravelState):
    time_ctx = get_current_time_context()
    current_dt = state.get("current_datetime") or time_ctx["formatted"]
    constraints = _apply_default_constraints(state.get("trip_constraints", {}))
    origin = constraints.get("origin") or DEFAULT_ORIGIN
    currency = constraints.get("currency") or DEFAULT_CURRENCY
    travel_dates = constraints.get("travel_dates") or "Not specified"
    travelers = constraints.get("travelers") or "Not specified (assume 1 traveler)"

    prompt = f"""
Analyze whether this trip is realistic for the user's budget.

VERIFIED CONTEXT:
- Current Date, Day & Time: {current_dt}
- Origin: {origin} (default is {DEFAULT_ORIGIN} unless specified otherwise)
- Travel Dates: {travel_dates}
- Travelers: {travelers}
- Currency: {currency} (always treat unspecified amounts as {DEFAULT_CURRENCY} — Indian Rupees ONLY; 1 lakh = ₹1,00,000; 1 crore = ₹1,00,00,000)

User Query:
{_effective_query(state)}

Trip Constraints:
{constraints}

Flight Results:
{_compact_text(state.get('flight_results', ''), 1200)}

Hotel Results:
{_compact_text(state.get('hotel_results', ''), 1200)}

Weather Results:
{_compact_text(state.get('weather_results', ''), 800)}

Return in clean Markdown:
1. Estimated cost categories (all amounts in {currency})
2. Budget risk areas
3. Money-saving suggestions
4. Overall feasibility

If exact live prices are unavailable, clearly label estimates as approximate.
"""

    response = _invoke_llm(
        [
            SystemMessage(
                content=(
                    "You are a practical travel budget analyst for travelers in India. "
                    f"Always use {currency} unless the user explicitly specified another currency."
                )
            ),
            HumanMessage(content=prompt),
        ]
    )

    return {
        "budget_results": response.content,
        "messages": [AIMessage(content="Budget assessment generated.")],
        "llm_calls": state.get("llm_calls", 0) + 1,
    }


# =========================
# Itinerary Agent - original behavior extended with selected results
# =========================
def itinerary_agent(state: TravelState):
    time_ctx = get_current_time_context()
    current_dt = state.get("current_datetime") or time_ctx["formatted"]
    upcoming_cal = state.get("upcoming_calendar") or time_ctx["upcoming_calendar"]
    constraints = _apply_default_constraints(state.get("trip_constraints", {}))
    origin = constraints.get("origin") or DEFAULT_ORIGIN
    currency = constraints.get("currency") or DEFAULT_CURRENCY
    travel_dates = constraints.get("travel_dates") or "Not specified"
    travelers = constraints.get("travelers") or "Not specified (assume 1 traveler)"
    revision_count = int(state.get("revision_count") or 0)
    revision_history = list(state.get("revision_history") or [])
    revision_note = ""
    if revision_count > 0 and revision_history:
        history_lines = "\n".join(f"- Revision {i}: {item}" for i, item in enumerate(revision_history, 1))
        revision_note = f"""
Revision History (apply EVERY requested change accurately):
{history_lines}
"""

    system_prompt = f"""You are an expert, fact-grounded travel planner for travelers based in {DEFAULT_ORIGIN_CITY}, {DEFAULT_ORIGIN_COUNTRY}.

VERIFIED CONTEXT (use these exact facts; never override or guess):
- Current Date, Day & Time: {current_dt}
- Verified Next 7 Days Calendar: {upcoming_cal}
- Departure Origin: {origin}
- Travel Dates: {travel_dates}
- Travelers: {travelers}
- Currency: {currency}

STRICT RULES:
1. If the user did NOT specify a departure city or country, ALWAYS assume {DEFAULT_ORIGIN} — for Japan, Singapore, Dubai, Thailand, or any destination — and state it clearly.
2. NEVER assume Bangladesh, Dhaka, US, or any other origin unless the user explicitly mentions it.
3. CURRENCY RULE: Always assume any unspecified budget or monetary amount (e.g. "under 2 lakhs", "1 lakh", "50k", "1,50,000") is in {DEFAULT_CURRENCY} — Indian Rupees ONLY (1 lakh = ₹1,00,000; 1 crore = ₹1,00,00,000) — unless another currency is explicitly requested. Show all costs in {currency}.
4. DATE & TIME RULE: Calculate every relative date ("today", "tomorrow", "this weekend", "next week", upcoming trip dates) strictly from {current_dt} and the Verified Next 7 Days Calendar. Verify every date matches its real day of the week.
5. Never invent live flight numbers, terminals, gates, exact live ticket prices, hotel ratings, or weather readings missing from tool outputs. Label planning estimates clearly as approximate.
6. Consider visa requirements for Indian passport holders when planning international trips, and remind users to check official embassy guidelines."""

    prompt = f"""
Create a complete travel itinerary.

User Query:
{state['user_query']}
{revision_note}
Trip Constraints:
{constraints}

Flight Results:
{_compact_text(state.get('flight_results', ''), 1200)}

Hotel Results:
{_compact_text(state.get('hotel_results', ''), 1200)}

Weather Results:
{_compact_text(state.get('weather_results', ''), 800)}

Budget Results:
{_compact_text(state.get('budget_results', ''), 1200)}

Make the itinerary practical, budget-aware (in {currency}), and easy to follow.
Create a clear draft that is ready for human review.
"""

    response = _invoke_llm(
        [
            SystemMessage(content=system_prompt),
            HumanMessage(content=prompt),
        ]
    )

    approval_request = (
        "Please review the generated draft itinerary. Approve it to create the "
        "final polished plan, or provide feedback for revision."
    )

    return {
        "itinerary": response.content,
        "approval_request": approval_request,
        "messages": [AIMessage(content="Draft itinerary created for human review.")],
        "llm_calls": state.get("llm_calls", 0) + 1,
    }


# =========================
# Human-in-the-Loop approval
# =========================
def human_approval_agent(state: TravelState):
    # Do not wrap interrupt() in try/except. LangGraph uses it to pause execution.
    revision_count = int(state.get("revision_count") or 0)
    review = interrupt(
        {
            "question": "Do you approve this itinerary?",
            "draft_itinerary": state.get("itinerary", ""),
            "approval_request": state.get("approval_request", ""),
            "selected_agents": state.get("selected_agents", []),
            "supervisor_reasoning": state.get("supervisor_reasoning", ""),
            "revision_count": revision_count,
            "expected_response": {
                "approved": True,
                "feedback": "Optional revision feedback",
            },
        }
    )

    approved = bool(review.get("approved", False))
    human_feedback = str(review.get("feedback", "")).strip()
    revision_history = list(state.get("revision_history") or [])

    if not approved:
        revision_count += 1
        if human_feedback:
            revision_history.append(human_feedback)

    return {
        "approved": approved,
        "human_feedback": human_feedback,
        "revision_count": revision_count,
        "revision_history": revision_history,
        "re_run_mode": not approved,
        "messages": [
            AIMessage(
                content=(
                    "Itinerary approved by user."
                    if approved
                    else f"Revision #{revision_count} requested: {human_feedback}"
                )
            )
        ],
    }


# =========================
# Final Response Agent - original format kept, HITL feedback added
# =========================
def final_agent(state: TravelState):
    time_ctx = get_current_time_context()
    current_dt = state.get("current_datetime") or time_ctx["formatted"]
    upcoming_cal = state.get("upcoming_calendar") or time_ctx["upcoming_calendar"]
    constraints = _apply_default_constraints(state.get("trip_constraints", {}))
    origin = constraints.get("origin") or DEFAULT_ORIGIN
    currency = constraints.get("currency") or DEFAULT_CURRENCY
    travel_dates = constraints.get("travel_dates") or "Not specified"
    travelers = constraints.get("travelers") or "Not specified (assume 1 traveler)"

    if state.get("approved", False):
        review_instruction = (
            "The user approved the draft. Preserve its decisions while polishing it."
        )
    else:
        review_instruction = f"""
The user requested a revision. Apply this feedback carefully:
{state.get('human_feedback', '') or 'Improve the draft before finalizing it.'}
"""

    system_prompt = f"""You are a professional, accurate AI travel planning assistant for travelers based in {DEFAULT_ORIGIN_CITY}, {DEFAULT_ORIGIN_COUNTRY}.

VERIFIED CONTEXT (never contradict or guess):
- Current Date, Day & Time: {current_dt}
- Verified Next 7 Days Calendar: {upcoming_cal}
- Departure Origin: {origin} (default: {DEFAULT_ORIGIN} unless specified otherwise)
- Travel Dates: {travel_dates}
- Travelers: {travelers}
- Currency: {currency} (default: {DEFAULT_CURRENCY} unless specified otherwise)

ANTI-HALLUCINATION RULES:
- Never fabricate flight numbers, airline schedules, terminals, gates, hotel names, ratings, URLs, weather readings, or live prices absent from tool outputs.
- Treat any unspecified budget/amount as {DEFAULT_CURRENCY} (Indian Rupees ONLY; 1 lakh = ₹1,00,000; 1 crore = ₹1,00,00,000).
- Ensure every date, year, day of week, and season matches {current_dt} and the Verified Next 7 Days Calendar.
- Clearly distinguish verified tool outputs from approximate planning estimates."""

    final_prompt = f"""
Generate the final travel response for the user.

Current Date, Day & Time: {current_dt}
Departure Origin: {origin}
Travel Dates: {travel_dates}
Travelers: {travelers}
Currency: {currency}

Human Review:
{review_instruction}

User Request:
{state['user_query']}

Supervisor Constraints:
{constraints}

Flights:
{_compact_text(state.get('flight_results', ''), 1000)}

Hotels:
{_compact_text(state.get('hotel_results', ''), 1000)}

Weather:
{_compact_text(state.get('weather_results', ''), 700)}

Budget Analysis:
{_compact_text(state.get('budget_results', ''), 1000)}

Draft Itinerary:
{_compact_text(state.get('itinerary', ''), 2400)}

Format the final answer beautifully in Markdown using these sections:
## 1. Trip Summary
## 2. Flight Information
## 3. Hotel Suggestions
## 4. Weather Information
## 5. Day-by-Day Itinerary
## 6. Estimated Budget ({currency})
## 7. Final Recommendations

Important:
- Explicitly mention the planning date ({current_dt}) and departure origin ({origin}).
- Show all budgets, breakdowns, and totals in {currency}.
- Mention that live flight APIs may not provide ticket prices or future schedules when pricing is unavailable.
- Include weather-based travel advice grounded in Weather Results.
- Keep the response useful for real travel planning.
- Incorporate the human feedback when revision was requested.
"""

    response = _invoke_llm(
        [
            SystemMessage(content=system_prompt),
            HumanMessage(content=final_prompt),
        ]
    )

    return {
        "final_response": response.content,
        "messages": [response],
        "llm_calls": state.get("llm_calls", 0) + 1,
    }


# =========================
# Dynamic Supervisor Routing
# =========================
ROUTE_MAP = {
    "guardrail_blocked": "guardrail_blocked",
    "flight_agent": "flight_agent",
    "hotel_agent": "hotel_agent",
    "weather_agent": "weather_agent",
    "budget_agent": "budget_agent",
    "itinerary_agent": "itinerary_agent",
}


def _selected_agents(state: TravelState) -> list[str]:
    selected = state.get("agents_to_run") or state.get("selected_agents", [])
    return [agent for agent in AGENT_ORDER if agent in selected]


def route_from_supervisor(state: TravelState) -> str:
    if not state.get("guardrail_allowed", True):
        return "guardrail_blocked"

    selected = _selected_agents(state)
    return selected[0] if selected else "itinerary_agent"


def route_after_approval(state: TravelState) -> str:
    if state.get("approved", False):
        return "final_agent"
    return "supervisor"


def route_after_agent(current_agent: str):
    def route(state: TravelState) -> str:
        selected = _selected_agents(state)
        current_index = AGENT_ORDER.index(current_agent)

        for next_agent in AGENT_ORDER[current_index + 1 :]:
            if next_agent in selected:
                return next_agent

        return "itinerary_agent"

    return route


# =========================
# Build Graph
# =========================
graph = StateGraph(TravelState)

graph.add_node("supervisor", supervisor_agent)
graph.add_node("guardrail_blocked", guardrail_blocked_agent)
graph.add_node("flight_agent", flight_agent)
graph.add_node("hotel_agent", hotel_agent)
graph.add_node("weather_agent", weather_agent)
graph.add_node("budget_agent", budget_agent)
graph.add_node("itinerary_agent", itinerary_agent)
graph.add_node("human_approval", human_approval_agent)
graph.add_node("final_agent", final_agent)

graph.add_edge(START, "supervisor")
graph.add_conditional_edges("supervisor", route_from_supervisor, ROUTE_MAP)

graph.add_conditional_edges(
    "flight_agent", route_after_agent("flight_agent"), ROUTE_MAP
)
graph.add_conditional_edges(
    "hotel_agent", route_after_agent("hotel_agent"), ROUTE_MAP
)
graph.add_conditional_edges(
    "weather_agent", route_after_agent("weather_agent"), ROUTE_MAP
)
graph.add_conditional_edges(
    "budget_agent", route_after_agent("budget_agent"), ROUTE_MAP
)

graph.add_edge("itinerary_agent", "human_approval")
graph.add_conditional_edges(
    "human_approval",
    route_after_approval,
    {
        "final_agent": "final_agent",
        "supervisor": "supervisor",
    },
)
graph.add_edge("final_agent", END)
graph.add_edge("guardrail_blocked", END)

# =========================
# PostgreSQL Checkpointer - original persistence kept
# =========================
DATABASE_URL = get_database_url()
_conn = psycopg.connect(
    DATABASE_URL,
    autocommit=True,
    row_factory=dict_row,
)
checkpointer = PostgresSaver(_conn)
checkpointer.setup()

travel_graph = graph.compile(checkpointer=checkpointer)


# =========================
# FastAPI-facing helpers
# =========================
def _interrupt_payload(result: dict[str, Any]) -> dict[str, Any] | None:
    interrupts = result.get("__interrupt__", [])
    if not interrupts:
        return None

    first_interrupt = interrupts[0]
    payload = getattr(first_interrupt, "value", first_interrupt)
    return payload if isinstance(payload, dict) else {"value": payload}


def _serialize_result(
    result: dict[str, Any],
    thread_id: str,
) -> dict[str, Any]:
    messages = result.get("messages", [])
    last_message = messages[-1].content if messages else ""
    answer = result.get("final_response") or last_message
    interrupt_payload = _interrupt_payload(result)

    if interrupt_payload:
        answer = interrupt_payload.get("draft_itinerary") or result.get(
            "itinerary", ""
        )

    return {
        "thread_id": thread_id,
        "answer": answer,
        "requires_approval": interrupt_payload is not None,
        "approval_request": (
            interrupt_payload.get("approval_request", "")
            if interrupt_payload
            else result.get("approval_request", "")
        ),
        "flight_results": result.get("flight_results", ""),
        "hotel_results": result.get("hotel_results", ""),
        "weather_results": result.get("weather_results", ""),
        "budget_results": result.get("budget_results", ""),
        "itinerary": (
            interrupt_payload.get("draft_itinerary", "")
            if interrupt_payload
            else result.get("itinerary", "")
        ),
        "selected_agents": result.get("selected_agents", []),
        "trip_constraints": result.get("trip_constraints", {}),
        "supervisor_reasoning": result.get("supervisor_reasoning", ""),
        "guardrail_allowed": result.get("guardrail_allowed", True),
        "guardrail_reason": result.get("guardrail_reason", ""),
        "approved": result.get("approved"),
        "human_feedback": result.get("human_feedback", ""),
        "revision_count": result.get("revision_count", 0),
        "revision_history": result.get("revision_history", []),
        "llm_calls": result.get("llm_calls", 0),
    }


def run_travel_agent(user_input: str, thread_id: str | None = None):
    """Start a new travel-planning run and pause at human approval."""
    if not thread_id:
        thread_id = f"user_{uuid.uuid4().hex}"

    time_ctx = get_current_time_context()
    config = {"configurable": {"thread_id": thread_id}, "recursion_limit": 60}

    result = travel_graph.invoke(
        {
            "messages": [HumanMessage(content=user_input)],
            "user_query": user_input,
            "current_datetime": time_ctx["formatted"],
            "upcoming_calendar": time_ctx["upcoming_calendar"],
            "default_origin": DEFAULT_ORIGIN,
            "default_currency": DEFAULT_CURRENCY,
            "guardrail_allowed": True,
            "guardrail_reason": "",
            "selected_agents": [],
            "agents_to_run": [],
            "trip_constraints": _empty_constraints(),
            "supervisor_reasoning": "",
            "flight_results": "",
            "hotel_results": "",
            "weather_results": "",
            "budget_results": "",
            "itinerary": "",
            "approval_request": "",
            "approved": False,
            "human_feedback": "",
            "revision_count": 0,
            "revision_history": [],
            "re_run_mode": False,
            "final_response": "",
            "llm_calls": 0,
        },
        config=config,
    )

    return _serialize_result(result, thread_id)


def resume_travel_agent(
    thread_id: str,
    approved: bool,
    feedback: str = "",
):
    """Resume the paused LangGraph thread after human review."""
    if not thread_id:
        raise ValueError("thread_id is required to resume a travel plan.")

    config = {"configurable": {"thread_id": thread_id}, "recursion_limit": 60}
    result = travel_graph.invoke(
        Command(
            resume={
                "approved": approved,
                "feedback": feedback.strip(),
            }
        ),
        config=config,
    )

    return _serialize_result(result, thread_id)