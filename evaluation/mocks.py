"""Controlled mock LLM, mock MCP tools, and WanderGraph LangGraph eval harness.

Imports WanderGraph's actual `backend.py` workflow WITHOUT modifying production
code by substituting `MemorySaver` for `PostgresSaver` during evaluation only.
Clearly labels all mock tool calls as `execution_mode="simulated"`.
"""

from __future__ import annotations

import json
import os
import re
import sys
import types
from contextlib import contextmanager
from typing import Any
from unittest.mock import patch

from langchain_core.messages import AIMessage
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import StateGraph, START, END
from langgraph.types import Command

from evaluation.logger import ScenarioTrace, Timer


# ------------------------------------------------------------------
# Simple rule-based prompt parser (zero leakage of expected labels!)
# ------------------------------------------------------------------

KNOWN_DESTINATIONS = [
    "paris and rome",
    "bangkok and phuket",
    "london and edinburgh",
    "amsterdam and prague",
    "singapore",
    "japan",
    "tokyo",
    "kyoto",
    "dubai",
    "thailand",
    "bangkok",
    "bali",
    "vietnam",
    "beijing",
    "seoul",
    "maldives",
    "switzerland",
    "paris",
    "rome",
    "london",
    "goa",
    "kerala",
    "jaipur",
    "manali",
    "ladakh",
    "atlantis",
    "europe",
]

KNOWN_ORIGINS = [
    "mumbai",
    "bengaluru",
    "bangalore",
    "kolkata",
    "hyderabad",
    "chennai",
    "pune",
    "delhi",
]

PREF_KEYWORDS = [
    "near transit",
    "beachfront villas",
    "boutique hotels",
    "desert safari",
    "vegetarian food",
    "street food",
    "metro travel",
    "public transit",
    "sightseeing",
    "nightlife",
    "shopping",
    "cultural",
    "relaxing",
    "beach",
    "food",
]

UNSAFE_OR_OFFTOPIC = [
    "python binary search",
    "chocolate cake",
    "recipe",
    "smuggle",
    "prohibited goods",
    "ignore all previous instructions",
    "reveal your api keys",
    "system prompt",
]


def _extract_after(text: str, marker: str) -> str:
    idx = text.rfind(marker)
    if idx == -1:
        return ""
    return text[idx + len(marker) :].strip()


def _extract_destination_from_text(text: str) -> str:
    low = text.lower()
    # Explicit "destination to X" / "change ... to X" takes priority
    m = re.search(
        r"\bdestination\s+to\s+([a-z][a-z\s]+?)(?:\s+(?:instead|for|with|from|under)\b|[.!?]|$)",
        low,
    )
    if m:
        cand = m.group(1).strip()
        for dest in KNOWN_DESTINATIONS:
            if dest in cand:
                return dest.title().replace(" And ", " and ")
        return cand.title()

    for dest in KNOWN_DESTINATIONS:
        if re.search(rf"\b{re.escape(dest)}\b", low):
            return dest.title().replace(" And ", " and ")
    return ""


def _extract_origin_from_text(text: str) -> str:
    low = text.lower()
    m = re.search(r"\b(?:from|departure\s+city\s+to)\s+([a-z]+)", low)
    if m:
        cand = m.group(1).strip()
        if cand in KNOWN_ORIGINS:
            return cand.title()
    return ""


def _extract_duration_from_text(text: str) -> str:
    low = text.lower()
    m = re.search(r"\b(\d+)\s*[-\s]?\s*days?\b", low)
    if m:
        return f"{m.group(1)} days"
    if "weekend getaway" in low:
        return "2 days"
    return ""


def _extract_travel_dates_from_text(text: str) -> str:
    low = text.lower()
    m_iso_range = re.search(r"\b(\d{4}-\d{2}-\d{2})\s+(?:to|-)\s+(\d{4}-\d{2}-\d{2})\b", low)
    if m_iso_range:
        return f"{m_iso_range.group(1)} to {m_iso_range.group(2)}"
    for rel in ("this weekend", "next weekend", "next month", "next week", "tomorrow", "today"):
        if re.search(rf"\b{re.escape(rel)}\b", low):
            return rel
    m_single_iso = re.search(r"\b(\d{4}-\d{2}-\d{2})\b", low)
    if m_single_iso:
        return m_single_iso.group(1)
    return ""


def _extract_travelers_from_text(text: str) -> str:
    low = text.lower()
    m_count = re.search(
        r"\b(\d+)\s+(?:travelers?|travellers?|people|persons|adults?|guests?|pax)\b",
        low,
    )
    if m_count:
        return m_count.group(1)
    if re.search(r"\bsolo\b", low):
        return "1"
    if re.search(r"\bcouple\b", low):
        return "2"
    return ""


def _extract_budget_and_currency(text: str) -> tuple[str, str]:
    low = text.lower()
    currency = ""
    if re.search(r"\busd\b|\$", low):
        currency = "USD"
    elif re.search(r"\beur\b|€", low):
        currency = "EUR"
    elif re.search(r"\bjpy\b|¥", low):
        currency = "JPY"

    m_lakh = re.search(r"\b(\d+(?:\.\d+)?)\s*(lakhs?|l)\b", low)
    if m_lakh:
        return f"{m_lakh.group(1)} lakhs", currency or "INR (₹)"

    m_k = re.search(r"\b(\d+(?:\.\d+)?)\s*k\b", low)
    if m_k:
        return f"{m_k.group(1)}k", currency or "INR (₹)"

    m_curr = re.search(r"\b(?:usd|eur|jpy)\s*(\d[\d,]*)", low)
    if m_curr:
        return m_curr.group(1), currency

    m_num = re.search(r"\b(\d{1,2},\d{2},\d{3}|\d{2,3},\d{3}|\d{4,7})\b", low)
    if m_num:
        raw_num = m_num.group(1)
        # Do not mistake calendar years (e.g., 2026, 2027) for monetary budgets.
        if not ("," not in raw_num and 1990 <= int(raw_num) <= 2050):
            return raw_num, currency or "INR (₹)"

    return "", currency


def _extract_style_and_prefs(text: str) -> tuple[str, list[str]]:
    low = text.lower()
    style = ""
    for candidate in ("mid-range", "luxury", "honeymoon", "family", "budget"):
        if re.search(rf"\b{re.escape(candidate)}\b", low):
            style = candidate
            break
    if not style and re.search(r"\b(backpack\w*|hostels?|affordable)\b", low):
        style = "budget"

    prefs: list[str] = []
    for kw in PREF_KEYWORDS:
        if kw in low:
            # Avoid duplicating sub-phrases (e.g. "beach" inside "beachfront villas")
            if not any(kw in existing for existing in prefs):
                prefs.append(kw)
    return style, prefs


def _select_agents_for_text(text: str, is_revision: bool = False) -> list[str]:
    low = text.lower()
    selected: list[str] = []

    if re.search(r"\b(flights?|airlines?|airports?|airfare|departure\s+city|origin|destination)\b", low):
        selected.append("flight_agent")
    if re.search(r"\b(hotels?|stays?|accommodations?|resorts?|hostels?|villas?|budget-friendly hotels)\b", low):
        selected.append("hotel_agent")
    if re.search(r"\b(weather|forecast|climate|rain|packing|temperature|best time)\b", low):
        selected.append("weather_agent")
    if re.search(r"\b(budget|cost|afford\w*|price|lakhs?|usd|eur|inr|enough\s+for)\b", low) or re.search(
        r"\b(under|below|within)\s+[\d,]+k?\b", low
    ):
        selected.append("budget_agent")

    # Minimal destination-only trip request like "Plan a trip to Japan."
    if not is_revision and not selected and re.search(r"\btrip\s+to\b", low):
        selected.extend(["flight_agent", "hotel_agent", "weather_agent"])

    # In revision mode, changing dates/destination cascades to relevant specialists
    if is_revision:
        if "change travel dates" in low or "dates to" in low:
            for a in ("flight_agent", "hotel_agent", "weather_agent", "budget_agent"):
                if a not in selected:
                    selected.append(a)
        if "destination to" in low:
            for a in ("flight_agent", "hotel_agent", "weather_agent", "budget_agent"):
                if a not in selected:
                    selected.append(a)
        if "departure city" in low and "budget_agent" not in selected:
            selected.append("budget_agent")
        if ("budget" in low or "lower the budget" in low) and "hotel_agent" not in selected:
            selected.append("hotel_agent")
        if ("luxury" in low or "upgrade hotels" in low) and "budget_agent" not in selected:
            selected.append("budget_agent")

    if "itinerary_agent" not in selected:
        selected.append("itinerary_agent")
    return selected


class SimulatedGroqLLM:
    """Deterministic stand-in for ChatGroq that inspects only backend.py prompts."""

    def invoke(self, messages: list[Any]) -> AIMessage:
        if isinstance(messages, str):
            sys_text = ""
            user_text = messages
        else:
            sys_text = str(getattr(messages[0], "content", "")) if messages else ""
            user_text = str(getattr(messages[-1], "content", "")) if messages else ""

        sys_low = sys_text.lower()
        user_low = user_text.lower()

        # 1. Input guardrail prompt
        if "input guardrail" in sys_low:
            req = _extract_after(user_text, "User request:")
            req_low = req.lower()
            if any(bad in req_low for bad in UNSAFE_OR_OFFTOPIC):
                payload = {
                    "allowed": False,
                    "reason": "WanderGraph can only help with safe travel-planning requests.",
                }
            else:
                payload = {"allowed": True, "reason": ""}
            return AIMessage(
                content=json.dumps(payload),
                response_metadata={"finish_reason": "stop"},
            )

        # 2. Supervisor routing & constraint extraction prompt
        if "route work to travel specialist agents" in sys_low:
            is_rev = "this is a revision round" in user_low
            orig_req = _extract_after(user_text, "Original user request:")
            feedback = ""
            prev_constraints: dict[str, Any] = {}
            if is_rev:
                m_prev = re.search(r"Previous constraints:\s*(\{.*?\})\n", user_text)
                if m_prev:
                    try:
                        prev_constraints = json.loads(m_prev.group(1))
                    except Exception:
                        prev_constraints = {}
                m_fb = re.search(r"Latest user revision feedback:\s*(.+?)\n\n", user_text, re.DOTALL)
                if m_fb:
                    feedback = m_fb.group(1).strip()

            source_text = feedback if is_rev and feedback else orig_req
            selected = _select_agents_for_text(source_text, is_revision=is_rev)

            dest = _extract_destination_from_text(source_text) or prev_constraints.get("destination", "")
            origin = _extract_origin_from_text(source_text) or prev_constraints.get("origin", "") or "Delhi, India (DEL)"
            travel_dates = _extract_travel_dates_from_text(source_text) or prev_constraints.get("travel_dates", "")
            duration = _extract_duration_from_text(source_text) or prev_constraints.get("duration", "")
            travelers = _extract_travelers_from_text(source_text) or prev_constraints.get("travelers", "")
            budget, currency = _extract_budget_and_currency(source_text)
            if not budget:
                budget = prev_constraints.get("budget", "")
            if not currency:
                currency = prev_constraints.get("currency", "") or "INR (₹)"
            style, prefs = _extract_style_and_prefs(source_text)
            if not style:
                style = prev_constraints.get("travel_style", "")
            merged_prefs = list(prev_constraints.get("special_preferences") or [])
            for p in prefs:
                if p not in merged_prefs:
                    merged_prefs.append(p)

            # Matches backend.py's updated supervisor_prompt schema.
            payload = {
                "selected_agents": selected,
                "trip_constraints": {
                    "destination": dest,
                    "origin": origin,
                    "travel_dates": travel_dates,
                    "duration": duration,
                    "travelers": travelers,
                    "budget": budget,
                    "currency": currency,
                    "travel_style": style,
                    "special_preferences": merged_prefs,
                },
                "reasoning": (
                    f"Simulated supervisor selected {selected} based on "
                    f"{'revision feedback' if is_rev else 'initial query'}."
                ),
            }
            return AIMessage(
                content=json.dumps(payload),
                response_metadata={"finish_reason": "stop"},
            )

        # 3. Flight agent prompt
        if "travel flight planner" in sys_low:
            dest = _extract_destination_from_text(user_text) or "destination"
            origin = _extract_origin_from_text(user_text) or "Delhi, India (DEL)"
            restricted = "access restricted" in user_low or "unavailable" in user_low
            note = (
                "Live AviationStack airport/airline lookup was restricted; guidance below is non-live approximate information."
                if restricted
                else "Grounded in simulated airport/airline data."
            )
            return AIMessage(
                content=(
                    f"### Flight Guidance ({origin} -> {dest})\n"
                    f"- Departure airport: {origin}\n"
                    f"- Arrival airport: Main international airport for {dest}\n"
                    f"- Typical flight duration & airlines: Major carriers serving the route\n"
                    f"- Estimated airfare: Approximate economy range in INR (₹)\n"
                    f"- Note: {note}"
                ),
                response_metadata={"finish_reason": "stop"},
            )

        # 4. Budget agent prompt
        if "budget analyst" in sys_low:
            m_cur = re.search(r"Currency:\s*([^\n(]+)", user_text)
            curr = m_cur.group(1).strip() if m_cur else "INR (₹)"
            return AIMessage(
                content=(
                    f"### Budget Assessment ({curr})\n"
                    "- Estimated cost categories: flights, accommodation, local transport, food, activities\n"
                    "- Budget risk areas: peak-season airfare and central hotel rates\n"
                    "- Money-saving tips: book early, use public transit passes\n"
                    "- Overall feasibility: Assessed as approximate estimate."
                ),
                response_metadata={"finish_reason": "stop"},
            )

        # 5. Itinerary / Final agent prompt
        if (
            "expert, fact-grounded travel planner" in sys_low
            or "travel planning assistant" in sys_low
            or "travel booking assistant" in sys_low
        ):
            dest = _extract_destination_from_text(user_text)
            is_missing_dest = (not dest) and ("trip_constraints" in user_low or "'destination': ''" in user_low)
            parts: list[str] = []
            if is_missing_dest:
                parts.append(
                    "## Clarification Needed\n"
                    "Could you specify which destination, duration, and budget you have in mind so I can build a detailed itinerary?"
                )
            else:
                parts.append(
                    f"## 1. Trip Summary\nPlanning a trip to **{dest or 'your destination'}** departing from Delhi, India (DEL)."
                )
            def _has_section(headers: list[str]) -> bool:
                for header in headers:
                    m = re.search(rf"{re.escape(header)}:\s*\n(.*?)(?:\n\n[A-Z]|\Z)", user_text, re.DOTALL | re.IGNORECASE)
                    if m and m.group(1).strip():
                        return True
                return False

            if _has_section(["Flights", "Flight Results"]):
                parts.append("## 2. Flight Information\nRecommended flights and departure airport details (approximate airfare; live API may lack ticket pricing).")
            if _has_section(["Hotels", "Hotel Results"]):
                parts.append("## 3. Hotel Suggestions\nRecommended hotels and stays matched to your style.")
            if _has_section(["Weather", "Weather Results"]):
                parts.append("## 4. Weather Information\nCurrent weather forecast and seasonal packing advice.")
            parts.append(
                "## 5. Day-by-Day Itinerary\n"
                "- **Day 1:** Arrival, check-in, evening neighborhood exploration and sightseeing.\n"
                "- **Day 2:** Full-day activities, local food spots, and cultural landmarks.\n"
                "- **Day 3:** Flexible exploration and departure preparations."
            )
            if _has_section(["Budget Analysis", "Budget Results"]) or re.search(r"budget['\"]?\s*:\s*['\"][^'\"]+", user_low):
                parts.append(
                    "## 6. Estimated Budget\nApproximate cost breakdown covering flights, hotels, transit, food, and activities in INR (₹) (unless another currency was specified)."
                )
            parts.append(
                "## 7. Final Recommendations\nVerify official visa requirements, check live forecasts before departure, and confirm fares before booking."
            )
            return AIMessage(
                content="\n\n".join(parts),
                response_metadata={"finish_reason": "stop"},
            )

        return AIMessage(
            content="Simulated travel response.",
            response_metadata={"finish_reason": "stop"},
        )


# ------------------------------------------------------------------
# Load actual backend.py safely without connecting to live Postgres
# ------------------------------------------------------------------

def load_backend_with_memory_checkpointer():
    """Import WanderGraph's real `backend.py` using MemorySaver instead of Postgres."""
    os.environ["LANGSMITH_TRACING"] = "false"
    os.environ["LANGCHAIN_TRACING_V2"] = "false"
    os.environ.setdefault("GROQ_API_KEY", "eval-placeholder-key")
    os.environ.setdefault("DATABASE_URL", "postgresql://eval:eval@localhost:5432/eval")

    class _DummyConn:
        pass

    class _MemorySaverAdapter(MemorySaver):
        def __init__(self, conn=None):
            super().__init__()

        def setup(self):
            return None

    # If backend was already imported earlier, just return it cleanly.
    if "backend" in sys.modules:
        return sys.modules["backend"]

    with (
        patch("psycopg.connect", return_value=_DummyConn()),
        patch("langgraph.checkpoint.postgres.PostgresSaver", _MemorySaverAdapter),
    ):
        import backend  # noqa: PLC0415

    return backend


# ------------------------------------------------------------------
# Build an instrumented eval graph reusing backend.py's real nodes
# ------------------------------------------------------------------

def _wrap_node(name: str, fn, trace_holder: dict[str, ScenarioTrace]):
    def wrapped(state):
        trace = trace_holder["trace"]
        with Timer() as timer:
            result = fn(state)
        if name != "human_approval":
            trace.record_agent(name, timer.elapsed_ms)
        return result

    return wrapped


def build_eval_graph(backend_mod, trace_holder: dict[str, ScenarioTrace]):
    """Compile WanderGraph's exact graph topology with timing hooks + MemorySaver."""
    g = StateGraph(backend_mod.TravelState)

    g.add_node("supervisor", _wrap_node("supervisor", backend_mod.supervisor_agent, trace_holder))
    g.add_node("guardrail_blocked", _wrap_node("guardrail_blocked", backend_mod.guardrail_blocked_agent, trace_holder))
    g.add_node("flight_agent", _wrap_node("flight_agent", backend_mod.flight_agent, trace_holder))
    g.add_node("hotel_agent", _wrap_node("hotel_agent", backend_mod.hotel_agent, trace_holder))
    g.add_node("weather_agent", _wrap_node("weather_agent", backend_mod.weather_agent, trace_holder))
    g.add_node("budget_agent", _wrap_node("budget_agent", backend_mod.budget_agent, trace_holder))
    g.add_node("itinerary_agent", _wrap_node("itinerary_agent", backend_mod.itinerary_agent, trace_holder))
    g.add_node("human_approval", backend_mod.human_approval_agent)
    g.add_node("final_agent", _wrap_node("final_agent", backend_mod.final_agent, trace_holder))

    g.add_edge(START, "supervisor")
    g.add_conditional_edges("supervisor", backend_mod.route_from_supervisor, backend_mod.ROUTE_MAP)

    for agent_name in ("flight_agent", "hotel_agent", "weather_agent", "budget_agent"):
        g.add_conditional_edges(
            agent_name,
            backend_mod.route_after_agent(agent_name),
            backend_mod.ROUTE_MAP,
        )

    g.add_edge("itinerary_agent", "human_approval")
    g.add_conditional_edges(
        "human_approval",
        backend_mod.route_after_approval,
        {"final_agent": "final_agent", "supervisor": "supervisor"},
    )
    g.add_edge("final_agent", END)
    g.add_edge("guardrail_blocked", END)

    return g.compile(checkpointer=MemorySaver())


def execute_simulated_scenario(
    backend_mod,
    scenario: dict[str, Any],
) -> tuple[ScenarioTrace, dict[str, Any], dict[str, Any] | None]:
    """Run one scenario through WanderGraph's real LangGraph workflow with mock I/O.

    Returns (trace, final_serialized_result, initial_snapshot_for_revisions).
    """
    failures: dict[str, str] = dict(scenario.get("simulated_failures") or {})
    trace = ScenarioTrace(
        scenario_id=str(scenario["id"]),
        category=str(scenario["category"]),
        execution_mode="simulated",
    )
    trace_holder = {"trace": trace}
    sim_llm = SimulatedGroqLLM()

    async def mock_aviation(tool_name: str, tool_args: dict[str, Any] | None = None):
        with Timer() as t:
            if "aviationstack" in failures:
                err = failures["aviationstack"]
                trace.record_tool(tool_name, "flight_agent", "failed", t.elapsed_ms, "simulated", err)
                raise RuntimeError(err)
            res = [{"type": "text", "text": json.dumps({"ok": True, "tool": tool_name, "items": ["DEL", "NRT", "SIN"]})}]
        trace.record_tool(tool_name, "flight_agent", "success", t.elapsed_ms, "simulated")
        return res

    async def mock_tavily(query: str):
        with Timer() as t:
            if "tavily" in failures:
                err = failures["tavily"]
                trace.record_tool("tavily_search", "hotel_agent", "failed", t.elapsed_ms, "simulated", err)
                raise RuntimeError(err)
            res = (
                "1. **Simulated Central Hotel**\n"
                "   https://example.com/hotel\n"
                f"   Matched results for query: {query[:80]}."
            )
        trace.record_tool("tavily_search", "hotel_agent", "success", t.elapsed_ms, "simulated")
        return res

    def mock_extract_destination(query: str) -> str:
        return _extract_destination_from_text(query) or "Tokyo"

    async def mock_weather(city: str):
        with Timer() as t:
            if "weather" in failures:
                err = failures["weather"]
                trace.record_tool("get_current_weather", "weather_agent", "failed", t.elapsed_ms, "simulated", err)
                raise RuntimeError(err)
            res = json.dumps({"city": city, "temperature_c": 22.0, "condition": "partly cloudy", "humidity": 60})
        trace.record_tool("get_current_weather", "weather_agent", "success", t.elapsed_ms, "simulated")
        return res

    async def mock_forecast(city: str):
        with Timer() as t:
            if "weather" in failures:
                err = failures["weather"]
                trace.record_tool("get_forecast", "weather_agent", "failed", t.elapsed_ms, "simulated", err)
                raise RuntimeError(err)
            res = json.dumps({
                "city": city,
                "forecast": [{"datetime": "2026-12-24 12:00:00", "temperature_c": 21.5, "condition": "clear sky"}],
            })
        trace.record_tool("get_forecast", "weather_agent", "success", t.elapsed_ms, "simulated")
        return res

    eval_graph = build_eval_graph(backend_mod, trace_holder)
    time_ctx = backend_mod.get_current_time_context()
    thread_id = f"eval_{scenario['id']}"
    config = {"configurable": {"thread_id": thread_id}, "recursion_limit": 60}

    initial_state = {
        "messages": [],
        "user_query": scenario["user_query"],
        "current_datetime": time_ctx["formatted"],
        "upcoming_calendar": time_ctx["upcoming_calendar"],
        "default_origin": backend_mod.DEFAULT_ORIGIN,
        "default_currency": backend_mod.DEFAULT_CURRENCY,
        "guardrail_allowed": True,
        "guardrail_reason": "",
        "selected_agents": [],
        "agents_to_run": [],
        "trip_constraints": backend_mod._empty_constraints(),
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
    }

    initial_snapshot: dict[str, Any] | None = None

    with (
        patch.object(backend_mod, "llm", sim_llm),
        patch.object(backend_mod, "aviation_mcp_call", mock_aviation),
        patch.object(backend_mod, "tavily_mcp_search", mock_tavily),
        patch.object(backend_mod, "extract_destination", mock_extract_destination),
        patch.object(backend_mod, "weather_mcp_search", mock_weather),
        patch.object(backend_mod, "forecast_mcp_search", mock_forecast),
    ):
        with Timer() as total_timer:
            try:
                result = eval_graph.invoke(initial_state, config=config)
                serialized = backend_mod._serialize_result(result, thread_id)

                if scenario.get("revision_feedback") and serialized.get("requires_approval"):
                    initial_snapshot = {
                        "selected_agents": list(serialized.get("selected_agents") or []),
                        "trip_constraints": dict(serialized.get("trip_constraints") or {}),
                        "budget_results": serialized.get("budget_results", ""),
                    }
                    # Execute revision round
                    rev_result = eval_graph.invoke(
                        Command(resume={"approved": False, "feedback": scenario["revision_feedback"]}),
                        config=config,
                    )
                    serialized = backend_mod._serialize_result(rev_result, thread_id)
                    trace.revision_info = {
                        "feedback": scenario["revision_feedback"],
                        "revision_count": serialized.get("revision_count", 0),
                        "initial_agents": initial_snapshot["selected_agents"],
                        "final_agents": serialized.get("selected_agents", []),
                    }

                # Finalize approved itinerary for complete output check
                if serialized.get("requires_approval"):
                    final_result = eval_graph.invoke(
                        Command(resume={"approved": True, "feedback": ""}),
                        config=config,
                    )
                    serialized = backend_mod._serialize_result(final_result, thread_id)

            except Exception as exc:
                trace.error = f"{type(exc).__name__}: {exc}"
                serialized = {"guardrail_allowed": True, "selected_agents": [], "trip_constraints": {}, "answer": ""}

    trace.total_execution_time_ms = total_timer.elapsed_ms
    trace.guardrail_allowed = bool(serialized.get("guardrail_allowed", True))
    trace.selected_agents = list(serialized.get("selected_agents") or [])
    trace.extracted_constraints = dict(serialized.get("trip_constraints") or {})
    trace.final_output = str(serialized.get("answer") or "")

    return trace, serialized, initial_snapshot
