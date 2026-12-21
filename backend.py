import os 
import certifi
from dotenv import load_dotenv

load_dotenv()

os.environ["SSL_CERT_FILE"] = certifi.where()
os.environ["REQUESTS_CA_BUNDLE"] = certifi.where()

from datetime import datetime, timedelta, timezone
from typing import TypedDict, Annotated
import operator
import re
import time
import uuid
import asyncio

try:
    from zoneinfo import ZoneInfo
    IST_TZ = ZoneInfo("Asia/Kolkata")
except Exception:
    # India does not observe DST; IST is always UTC+05:30
    IST_TZ = timezone(timedelta(hours=5, minutes=30), name="IST")

DEFAULT_ORIGIN_COUNTRY = "India"
DEFAULT_ORIGIN_CITY = "Delhi"
DEFAULT_ORIGIN_IATA = "DEL"
DEFAULT_CURRENCY = "INR (₹)"


def get_current_time_context() -> dict:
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
from langchain_core.messages import (
    AnyMessage,
    HumanMessage,
    AIMessage,
    SystemMessage,
)
from langchain_groq import ChatGroq
# from tools.tavily_tool import tavily_search
# from tools.flight_tool import search_flights
from mcp_client import tavily_mcp_search, aviation_mcp_call, extract_destination, forecast_mcp_search, weather_mcp_search


def get_database_url():
    database_url = os.getenv("DATABASE_URL")

    if not database_url:
        raise ValueError(
            "DATABASE_URL is missing. Please add your Render PostgreSQL External Database URL to .env"
        )

    if "sslmode=" not in database_url:
        separator = "&" if "?" in database_url else "?"
        database_url = f"{database_url}{separator}sslmode=require"

    return database_url


GROQ_API_KEY = os.getenv("GROQ_API_KEY")
if not GROQ_API_KEY:
    raise ValueError("GROQ_API_KEY is missing. Please add it to your .env file.")


# =========================
# LLM
# =========================

llm = ChatGroq(
    model="openai/gpt-oss-120b",
    api_key=GROQ_API_KEY,
    temperature=0.2,
    max_tokens=2500,
)


def _invoke_llm(messages, max_retries: int = 2):
    """Invoke Groq LLM with brief backoff on transient 429 TPM rate limits."""
    for attempt in range(max_retries + 1):
        try:
            return llm.invoke(messages)
        except Exception as e:
            err_text = str(e)
            is_rate_limit = "rate_limit" in err_text.lower() or "429" in err_text
            if not is_rate_limit or attempt >= max_retries:
                raise
            match = re.search(r"try again in\s+([0-9.]+)s", err_text, re.IGNORECASE)
            wait_seconds = min(float(match.group(1)) + 1.0, 25.0) if match else 10.0
            print(f"Groq TPM rate limit hit; retrying in {wait_seconds:.1f}s...")
            time.sleep(wait_seconds)


# =========================
# State
# =========================

class TravelState(TypedDict):
    messages: Annotated[list[AnyMessage], operator.add]
    user_query: str
    current_datetime: str
    upcoming_calendar: str
    default_origin: str
    flight_results: str
    hotel_results: str
    itinerary: str
    llm_calls: int
    weather_results: str


# =========================
# Flight Agent
# =========================

# def flight_agent(state: TravelState):
#     query = state["user_query"]
#     flight_data = search_flights(query)

#     return {
#         "flight_results": flight_data,
#         "messages": [
#             AIMessage(content="Flight results fetched.")
#         ],
#         "llm_calls": state.get("llm_calls", 0) + 1
#     }




# Flight Tool Router Prompt
FLIGHT_AGENT_PROMPT = """
You are a travel flight expert for travelers based in India.

VERIFIED CONTEXT (never override or guess):
- Current Date, Day & Time: {current_datetime}
- Default Origin (when user does not specify departure city/country): {default_origin}
- Default Currency: INR (₹) ONLY (1 lakh = ₹1,00,000; 1 crore = ₹1,00,00,000)

User Query:
{query}

Airport Information (from tool):
{airport_data}

Airline Information (from tool):
{airline_data}

Generate:

1. Likely departure airport (default to {default_origin} if user did not specify origin — never assume Bangladesh/Dhaka/US)
2. Likely arrival airport
3. Airlines commonly serving this route (clearly note if live API returned an error or restricted access; do NOT invent flight numbers, terminals, gates, or exact schedules)
4. Typical flight duration
5. Estimated airfare range in INR (₹) clearly labeled as approximate estimate
6. Peak season pricing warning aligned with {current_datetime}
7. Booking advice

Return concise, fact-grounded travel guidance.
"""




# Flight Agent
def flight_agent(state: TravelState):
    print("\nINSIDE FLIGHT AGENT\n")

    query = state["user_query"]
    current_dt = state.get("current_datetime") or get_current_time_context()["formatted"]
    default_origin = state.get("default_origin") or f"{DEFAULT_ORIGIN_CITY}, {DEFAULT_ORIGIN_COUNTRY} ({DEFAULT_ORIGIN_IATA})"

    try:

        airports = asyncio.run(
            aviation_mcp_call(
                "list_airports"
            )
        )

        airlines = asyncio.run(
            aviation_mcp_call(
                "list_airlines"
            )
        )


        print("\nAIRPORTS:", airports)
        print("\nAIRLINES:", airlines)

        prompt = FLIGHT_AGENT_PROMPT.format(
            current_datetime=current_dt,
            default_origin=default_origin,
            query=query,
            airport_data=str(airports)[:3000],
            airline_data=str(airlines)[:3000]
        )

        response = _invoke_llm([
            SystemMessage(
                content=(
                    "You are an expert, fact-grounded travel flight planner for travelers based in India. "
                    f"Today is {current_dt}. Default origin is {default_origin}. Default currency is INR (₹) only."
                )
            ),
            HumanMessage(content=prompt)
        ])

        flight_data = response.content

    except Exception as e:

        flight_data = f"Flight information unavailable: {str(e)}"

    return {
        "flight_results": flight_data,
        "messages": [
            AIMessage(
                content="Flight recommendations generated"
            )
        ],
        "llm_calls": state.get("llm_calls", 0) + 1
    }





# =========================
# Hotel Agent
# =========================

def hotel_agent(state: TravelState):
    time_ctx = get_current_time_context()
    query = f"Best hotels for {state['user_query']} {time_ctx['year']}"
    try:
        hotel_results = asyncio.run(tavily_mcp_search(query))
    except Exception as e:
        hotel_results = f"Hotel information unavailable: {str(e)}"

    return {
        "hotel_results": hotel_results,
        "messages": [
            AIMessage(content="Hotel information fetched.")
        ],
        "llm_calls": state.get("llm_calls", 0) + 1
    }




# =========================
# Weather Agent
# =========================

def _compact_text(value: object, max_chars: int = 2500) -> str:
    text = str(value or "").strip()
    if len(text) <= max_chars:
        return text
    return text[:max_chars].rsplit(" ", 1)[0] + "\n...[truncated]"


def weather_agent(state: TravelState):
    try:
        city = extract_destination(state["user_query"])
        if not city:
            raise ValueError("Could not determine destination city from query.")

        weather_data = asyncio.run(
            weather_mcp_search(city)
        )

        forecast_data = asyncio.run(
            forecast_mcp_search(city)
        )

        weather_results = f"""
Destination checked: {city}

Current Weather:
{weather_data}

Forecast:
{forecast_data}
""".strip()
    except Exception as e:
        weather_results = f"Weather information unavailable: {str(e)}"

    return {
        "weather_results": weather_results,
        "messages": [
            AIMessage(
                content="Weather information fetched"
            )
        ]
    }




# =========================
# Itinerary Agent
# =========================

def itinerary_agent(state: TravelState):
    time_ctx = get_current_time_context()
    current_dt = state.get("current_datetime") or time_ctx["formatted"]
    upcoming_cal = state.get("upcoming_calendar") or time_ctx["upcoming_calendar"]
    default_origin = state.get("default_origin") or f"{DEFAULT_ORIGIN_CITY}, {DEFAULT_ORIGIN_COUNTRY} ({DEFAULT_ORIGIN_IATA})"

    system_prompt = f"""You are an expert, fact-grounded travel planner for travelers based in {DEFAULT_ORIGIN_COUNTRY}.

VERIFIED CONTEXT (use these exact facts; never override or guess):
- Current Date, Day & Time: {current_dt}
- Verified Next 7 Days Calendar: {upcoming_cal}
- User Home Country / Default Origin: {default_origin}
- Default Currency: {DEFAULT_CURRENCY}

STRICT RULES:
1. If the user does NOT specify a departure city or country, ALWAYS assume they are departing from {DEFAULT_ORIGIN_CITY}, {DEFAULT_ORIGIN_COUNTRY} ({DEFAULT_ORIGIN_IATA}) — for Japan, Singapore, Dubai, Thailand, or any destination — and state that assumption clearly.
2. NEVER assume Bangladesh, Dhaka, US, or any other country/city as the origin unless the user explicitly mentions it.
3. For any relative date ("today", "tomorrow", "this weekend", "next week", upcoming trip dates), calculate dates accurately from {current_dt} and the Verified Next 7 Days Calendar above. Double-check every single date matches its real day of the week.
4. Only cite flight numbers, airlines, terminals, gates, and live schedules that explicitly appear in Flight Results. If live flight API data is unavailable or restricted, state that clearly and do NOT invent flight numbers or exact departure times.
5. Only cite hotel names and URLs that explicitly appear in Hotel Results. Label any estimated costs clearly as approximate estimates in {DEFAULT_CURRENCY}.
6. Only cite weather readings that explicitly appear in Weather Results. If weather data is unavailable or returned an error, say so instead of guessing.
7. CURRENCY RULE: Always assume any budget or monetary amount given without an explicit currency (e.g. "under 2 lakhs", "50k", "1.5L", "1,50,000") is in {DEFAULT_CURRENCY} — Indian Rupees ONLY (1 lakh = ₹1,00,000; 1 crore = ₹1,00,00,000) — unless the user explicitly names another currency.
8. Consider visa requirements specifically for {DEFAULT_ORIGIN_COUNTRY} passport holders for international trips, and advise verifying official embassy requirements before booking."""

    prompt = f"""
Create a complete travel itinerary.

User Query:
{state['user_query']}

Flight Results:
{state['flight_results']}

Hotel Results:
{state['hotel_results']}

Weather Results:
{state['weather_results']}

Make the itinerary practical, budget-aware (treat any stated budget/amount as {DEFAULT_CURRENCY} ONLY unless another currency is explicitly mentioned), and strictly grounded in the provided data.
"""

    response = _invoke_llm([
        SystemMessage(content=system_prompt),
        HumanMessage(content=prompt)
    ])

    return {
        "itinerary": response.content,
        "messages": [response],
        "llm_calls": state.get("llm_calls", 0) + 1
    }



# =========================
# Final Response Agent
# =========================

def final_agent(state: TravelState):
    time_ctx = get_current_time_context()
    current_dt = state.get("current_datetime") or time_ctx["formatted"]
    upcoming_cal = state.get("upcoming_calendar") or time_ctx["upcoming_calendar"]
    default_origin = state.get("default_origin") or f"{DEFAULT_ORIGIN_CITY}, {DEFAULT_ORIGIN_COUNTRY} ({DEFAULT_ORIGIN_IATA})"

    system_prompt = f"""You are a professional, accurate AI travel planning assistant for travelers based in {DEFAULT_ORIGIN_COUNTRY}.

VERIFIED CONTEXT (never contradict or guess):
- Current Date, Day & Time: {current_dt}
- Verified Next 7 Days Calendar: {upcoming_cal}
- User Home Country / Default Origin: {default_origin}
- Default Currency: {DEFAULT_CURRENCY}

ANTI-HALLUCINATION RULES:
- Never fabricate flight numbers, airline schedules, terminals, gates, hotel names, ratings, URLs, weather readings, or live prices not present in the provided tool outputs.
- Clearly distinguish between verified tool data and approximate planning estimates.
- If the user did not specify an origin, explicitly state that {DEFAULT_ORIGIN_CITY}, {DEFAULT_ORIGIN_COUNTRY} ({DEFAULT_ORIGIN_IATA}) was assumed as the default departure location.
- CURRENCY RULE: Always treat any budget or monetary amount given without an explicit currency (e.g. "under 2 lakhs", "50k", "1,50,000") as {DEFAULT_CURRENCY} — Indian Rupees ONLY (1 lakh = ₹1,00,000; 1 crore = ₹1,00,00,000). Show all prices, breakdowns, and totals in {DEFAULT_CURRENCY}.
- Ensure every date, year, day of week, and season aligns accurately with {current_dt} and the Verified Next 7 Days Calendar."""

    final_prompt = f"""
Generate the final travel response for the user.

Current Date, Day & Time: {current_dt}
Default Origin: {default_origin}

User Request:
{state['user_query']}

Flights:
{_compact_text(state['flight_results'], 1200)}

Hotels:
{_compact_text(state['hotel_results'], 1200)}

Weather:
{_compact_text(state['weather_results'], 800)}

Itinerary:
{_compact_text(state['itinerary'], 2600)}

Format the final answer beautifully in Markdown using these sections:

## 1. Trip Summary
## 2. Flight Information
## 3. Hotel Suggestions
## 4. Weather Information
## 5. Day-by-Day Itinerary
## 6. Estimated Budget ({DEFAULT_CURRENCY})
## 7. Final Recommendations


Important:
- Include the planning date ({current_dt}) and assumed departure location ({default_origin}) if not given by the user.
- Treat any amount/budget mentioned without an explicit currency as {DEFAULT_CURRENCY} (Indian Rupees) only, and show the full budget breakdown in {DEFAULT_CURRENCY}.
- Mention that live flight API may not provide ticket prices or future flight schedules (or if access was restricted).
- Include weather-based travel advice grounded in Weather Results.
- Keep the response useful for real travel planning.
"""

    response = _invoke_llm([
        SystemMessage(content=system_prompt),
        HumanMessage(content=final_prompt)
    ])

    return {
        "messages": [response],
        "llm_calls": state.get("llm_calls", 0) + 1
    }


# =========================
# Build Graph
# =========================

graph = StateGraph(TravelState)

graph.add_node("flight_agent", flight_agent)
graph.add_node("hotel_agent", hotel_agent)
graph.add_node("weather_agent", weather_agent)
graph.add_node("itinerary_agent", itinerary_agent)
graph.add_node("final_agent", final_agent)

graph.add_edge(START, "flight_agent")
graph.add_edge("flight_agent", "hotel_agent")
graph.add_edge("hotel_agent", "weather_agent")
graph.add_edge("weather_agent", "itinerary_agent")
graph.add_edge("itinerary_agent", "final_agent")
graph.add_edge("final_agent", END)


# =========================
# PostgreSQL Checkpointer
# =========================
DATABASE_URL = get_database_url()

_conn = psycopg.connect(
    DATABASE_URL,
    autocommit=True,
    row_factory=dict_row
)

checkpointer = PostgresSaver(_conn)
checkpointer.setup()

travel_graph = graph.compile(checkpointer=checkpointer)



# =========================
# Function for FastAPI
# =========================

def run_travel_agent(user_input: str, thread_id: str | None = None):
    if not thread_id:
        thread_id = f"user_{uuid.uuid4().hex}"

    config = {
        "configurable": {
            "thread_id": thread_id
        }
    }

    time_ctx = get_current_time_context()
    default_origin = f"{DEFAULT_ORIGIN_CITY}, {DEFAULT_ORIGIN_COUNTRY} ({DEFAULT_ORIGIN_IATA}; currency: {DEFAULT_CURRENCY})"

    result = travel_graph.invoke(
        {
            "messages": [
                HumanMessage(content=user_input)
            ],
            "user_query": user_input,
            "current_datetime": time_ctx["formatted"],
            "upcoming_calendar": time_ctx["upcoming_calendar"],
            "default_origin": default_origin,
            "flight_results": "",
            "hotel_results": "",
            "weather_results": "",
            "itinerary": "",
            "llm_calls": 0
        },
        config=config
    )

    final_answer = result["messages"][-1].content

    return {
        "thread_id": thread_id,
        "answer": final_answer,
        "flight_results": result.get("flight_results", ""),
        "hotel_results": result.get("hotel_results", ""),
        "weather_results": result.get("weather_results", ""),
        "itinerary": result.get("itinerary", ""),
        "llm_calls": result.get("llm_calls", 0),
    }