import os 
import certifi
from dotenv import load_dotenv

load_dotenv()

os.environ["SSL_CERT_FILE"] = certifi.where()
os.environ["REQUESTS_CA_BUNDLE"] = certifi.where()

from datetime import datetime, timedelta, timezone
from typing import TypedDict, Annotated
import operator
import uuid

try:
    from zoneinfo import ZoneInfo
    IST_TZ = ZoneInfo("Asia/Kolkata")
except Exception:
    # India does not observe DST; IST is always UTC+05:30
    IST_TZ = timezone(timedelta(hours=5, minutes=30), name="IST")

DEFAULT_ORIGIN_COUNTRY = "India"
DEFAULT_ORIGIN_CITY = "New Delhi"
DEFAULT_CURRENCY = "INR (₹)"


def get_current_time_context() -> dict:
    now = datetime.now(IST_TZ)
    return {
        "iso": now.isoformat(timespec="seconds"),
        "date": now.strftime("%d %B %Y"),
        "day": now.strftime("%A"),
        "time": now.strftime("%I:%M %p"),
        "year": str(now.year),
        "formatted": now.strftime("%A, %d %B %Y, %I:%M %p IST (UTC+05:30)"),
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
from tools.tavily_tool import tavily_search
from tools.flight_tool import search_flights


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
)


# =========================
# State
# =========================

class TravelState(TypedDict):
    messages: Annotated[list[AnyMessage], operator.add]
    user_query: str
    current_datetime: str
    default_origin: str
    flight_results: str
    hotel_results: str
    itinerary: str
    llm_calls: int


# =========================
# Flight Agent
# =========================

def flight_agent(state: TravelState):
    query = state["user_query"]
    flight_data = search_flights(query)

    return {
        "flight_results": flight_data,
        "messages": [
            AIMessage(content="Flight results fetched.")
        ],
        "llm_calls": state.get("llm_calls", 0) + 1
    }



# =========================
# Hotel Agent
# =========================

def hotel_agent(state: TravelState):
    time_ctx = get_current_time_context()
    query = f"Best hotels for {state['user_query']} {time_ctx['year']}"
    hotel_results = tavily_search(query)

    return {
        "hotel_results": hotel_results,
        "messages": [
            AIMessage(content="Hotel information fetched.")
        ],
        "llm_calls": state.get("llm_calls", 0) + 1
    }




# =========================
# Itinerary Agent
# =========================

def itinerary_agent(state: TravelState):
    current_dt = state.get("current_datetime") or get_current_time_context()["formatted"]
    origin = state.get("default_origin") or f"{DEFAULT_ORIGIN_CITY}, {DEFAULT_ORIGIN_COUNTRY} (default currency: {DEFAULT_CURRENCY})"

    system_prompt = f"""You are an expert, fact-grounded travel planner for travelers based in {DEFAULT_ORIGIN_COUNTRY}.

VERIFIED CONTEXT (use these exact facts; never override or guess):
- Current Date, Day & Time: {current_dt}
- User Home Country / Default Origin: {origin}
- Default Currency: {DEFAULT_CURRENCY}

STRICT RULES:
1. If the user does NOT specify a departure city or country, assume they are departing from {DEFAULT_ORIGIN_COUNTRY} (default hub: {DEFAULT_ORIGIN_CITY}, DEL) and state that assumption clearly.
2. NEVER assume Bangladesh, Dhaka, US, or any other country as the origin unless the user explicitly mentions it.
3. For any relative date ("today", "tomorrow", "this weekend", "next week", upcoming trip dates), calculate dates accurately from {current_dt}. Verify every date matches its real day of the week.
4. Only cite flight numbers, airlines, terminals, gates, and scheduled times that explicitly appear in Flight Results. If Flight Results are empty or unavailable, state clearly that live flight data was unavailable and do NOT invent flight numbers or exact departure times.
5. Only cite hotel names and links that explicitly appear in Hotel Results. Label any estimated nightly or total costs clearly as approximate estimates in {DEFAULT_CURRENCY}.
6. CURRENCY RULE: Always assume any budget or monetary amount given by the user (e.g. "under 2 lakhs", "budget 50,000", "1.5L") is in {DEFAULT_CURRENCY} — Indian Rupees ONLY — unless the user explicitly names another currency (such as USD, EUR, JPY, BDT). Interpret Indian numbering accurately (1 lakh = ₹1,00,000; 1 crore = ₹1,00,00,000). Never assume BDT, USD, or any other currency by default. Present all costs and totals in {DEFAULT_CURRENCY}.
7. Consider visa requirements specifically for {DEFAULT_ORIGIN_COUNTRY} passport holders when planning international trips, and advise verifying official embassy requirements before booking."""

    prompt = f"""
Create a complete, practical travel itinerary.

User Query:
{state['user_query']}

Flight Results:
{state['flight_results']}

Hotel Results:
{state['hotel_results']}

Make the itinerary practical, budget-aware (treat any stated budget/amount as {DEFAULT_CURRENCY} ONLY unless another currency is explicitly mentioned), and strictly grounded in the provided data.
"""

    response = llm.invoke([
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
    current_dt = state.get("current_datetime") or get_current_time_context()["formatted"]
    origin = state.get("default_origin") or f"{DEFAULT_ORIGIN_CITY}, {DEFAULT_ORIGIN_COUNTRY} (default currency: {DEFAULT_CURRENCY})"

    system_prompt = f"""You are a professional, accurate AI travel planning assistant for travelers based in {DEFAULT_ORIGIN_COUNTRY}.

VERIFIED CONTEXT (never contradict or guess):
- Current Date, Day & Time: {current_dt}
- User Home Country / Default Origin: {origin}
- Default Currency: {DEFAULT_CURRENCY}

ANTI-HALLUCINATION RULES:
- Never fabricate flight numbers, airline schedules, terminals, gates, hotel names, ratings, URLs, or live prices not present in the provided tool outputs.
- Clearly distinguish between verified data from tool outputs and approximate planning estimates.
- If the user did not specify an origin, explicitly state that {DEFAULT_ORIGIN_COUNTRY} ({DEFAULT_ORIGIN_CITY} / DEL) was assumed as the default departure location.
- CURRENCY RULE: Always treat any budget or monetary amount given without an explicit currency (e.g. "under 2 lakhs", "50k", "1,50,000") as {DEFAULT_CURRENCY} — Indian Rupees ONLY (1 lakh = ₹1,00,000; 1 crore = ₹1,00,00,000). Never assume BDT, USD, EUR, or any other currency by default. Show all prices, breakdowns, and totals in {DEFAULT_CURRENCY}.
- Ensure every date, year, day of week, and season aligns accurately with {current_dt}."""

    final_prompt = f"""
Generate the final travel response for the user.

Current Date, Day & Time: {current_dt}
Default Origin: {origin}

User Request:
{state['user_query']}

Flights:
{state['flight_results']}

Hotels:
{state['hotel_results']}

Itinerary:
{state['itinerary']}

Format the final answer cleanly in Markdown using these sections:

## 1. Trip Summary
## 2. Flight Information
## 3. Hotel Suggestions
## 4. Day-by-Day Itinerary
## 5. Estimated Budget ({DEFAULT_CURRENCY})
## 6. Final Recommendations

Important:
- Include the planning date ({current_dt}) and assumed departure location if not given by the user.
- Treat any amount/budget mentioned without an explicit currency as {DEFAULT_CURRENCY} (Indian Rupees) only, and show the full budget breakdown in {DEFAULT_CURRENCY}.
- Mention that the live flight API (AviationStack) does not provide ticket prices or future flight schedules if pricing is unavailable.
- Do not invent facts missing from the tool results; mark typical costs as rough estimates.
- Keep the response clear, concise, and useful for real travel planning.
"""

    response = llm.invoke([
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
graph.add_node("itinerary_agent", itinerary_agent)
graph.add_node("final_agent", final_agent)

graph.add_edge(START, "flight_agent")
graph.add_edge("flight_agent", "hotel_agent")
graph.add_edge("hotel_agent", "itinerary_agent")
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
    default_origin = f"{DEFAULT_ORIGIN_CITY}, {DEFAULT_ORIGIN_COUNTRY} (DEL; currency: {DEFAULT_CURRENCY})"

    result = travel_graph.invoke(
        {
            "messages": [
                HumanMessage(content=user_input)
            ],
            "user_query": user_input,
            "current_datetime": time_ctx["formatted"],
            "default_origin": default_origin,
            "flight_results": "",
            "hotel_results": "",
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
        "itinerary": result.get("itinerary", ""),
        "llm_calls": result.get("llm_calls", 0),
    }