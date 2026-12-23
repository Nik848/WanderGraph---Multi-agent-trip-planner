# WanderGraph — Multi-Agent Trip Planner

**WanderGraph** is an Agentic AI travel planning platform built with **LangGraph**, **FastAPI**, **Groq**, **PostgreSQL**, and the **Model Context Protocol (MCP)**. A supervisor agent validates incoming requests, dynamically dispatches specialized agents (flights, hotels, weather, budget, and itinerary), pauses for **Human-in-the-Loop (HITL)** review, supports **unlimited iterative revisions** that refresh affected specialist research, and unlocks a cleanly formatted multi-section PDF export once approved.

---

## Key Features

- **Supervisor Agent & Input Guardrail** — Filters out non-travel or unsafe prompts and extracts structured trip constraints (`destination`, `origin`, `travel_dates`, `duration`, `travelers`, `budget`, `currency`, `travel_style`, `special_preferences`). Selects only the specialists needed for each request and propagates extracted dates and traveler counts to all specialist agents.
- **MCP-Powered Live Tools** — Connects to three independent MCP servers (`tavily`, `aviationstack`, and a custom local `OpenWeather` FastMCP server) via `langchain-mcp-adapters`. Each server is loaded in isolation so one unavailable server does not break the others.
- **Multi-Round Human-in-the-Loop Revision Loop** — After drafting an itinerary, the LangGraph workflow pauses at `human_approval` using `interrupt()`. Users can request changes repeatedly; each revision routes back to `supervisor`, merges new constraints (e.g., adding a budget later), re-runs only newly needed or affected specialists, preserves untouched research, and generates a new draft until explicitly approved.
- **Fact-Grounded Defaults & Live Clock** — Defaults to **Delhi, India (`DEL`)** as the departure origin and **INR (`₹`)** as the currency (using Indian numbering: `1 lakh = ₹1,00,000`, `1 crore = ₹1,00,00,000`) unless the user specifies otherwise. Injects the live `Asia/Kolkata` (`IST`) date, day, time, and a verified next-7-days calendar into agent prompts to reduce date and location hallucinations.
- **PostgreSQL Persistence** — Uses `langgraph-checkpoint-postgres` (`PostgresSaver`) so conversation threads, draft checkpoints, and revision loops survive across requests.
- **Token-Budget Safeguards** — Compacts raw Tavily and Weather MCP payloads, caps prompt inputs, configures `reasoning_effort="low"` and `max_tokens=4000` on `openai/gpt-oss-120b`, and automatically retries transient Groq `429` TPM rate limits.
- **Minimalist Web UI & Complete PDF Export** — Features an editorial light theme, real `/health` status indicator, tabbed views (**Overview / Flights / Stays / Weather / Budget**), full shimmering **skeleton loading screen**, approval-gated bottom export bar, and a per-section **A4 PDF export** with clean margins, running page footers, zero blank pages, and page-separated sections for Overview & Itinerary, Flights, Stays, Weather, and Budget.
- **Multi-Agent Evaluation Framework & Tests** — Includes a 50-scenario evaluation suite (`evaluation/`) measuring routing accuracy, constraint extraction, tool execution success, itinerary completeness, revision success, unnecessary agent invocations, and dependency-based revision efficiency, plus unit tests (`tests/`) verifying `travel_dates` and `travelers` handling.

---

## Architecture & Workflow

```mermaid
flowchart TD
    U[User Request] --> S[supervisor_agent<br/>Guardrail + Planner]
    S -->|Blocked| GB[guardrail_blocked] --> E1[END]
    S -->|Dynamic Route| F[flight_agent<br/>AviationStack MCP]
    S -->|Dynamic Route| H[hotel_agent<br/>Tavily MCP]
    S -->|Dynamic Route| W[weather_agent<br/>Custom Weather MCP]
    S -->|Dynamic Route| B[budget_agent<br/>INR Cost Analysis]
    F --> I[itinerary_agent<br/>Draft Builder]
    H --> I
    W --> I
    B --> I
    I --> HA[human_approval<br/>LangGraph interrupt]
    HA -->|Request Changes<br/>approved = false| S
    HA -->|Approved<br/>approved = true| FA[final_agent<br/>Polished Plan]
    FA --> E2[END]
```

### How It Works

1. **Request & Guardrail** — The user submits a prompt via `POST /api/travel`. `supervisor_agent` verifies it is travel-related, extracts constraints (applying `Delhi, India (DEL)` and `INR (₹)` defaults), and selects the required specialist agents.
2. **Specialist Execution** — Only selected agents execute:
   - `flight_agent` queries `aviationstack-mcp` (`list_airports`, `list_airlines`) and combines results with route/airfare guidance.
   - `hotel_agent` queries the remote Tavily MCP server (`tavily_search`) and compacts the top 5 results.
   - `weather_agent` extracts the destination city and calls the local `custom_weather_mcp_server.py` (`get_current_weather`, `get_forecast`).
   - `budget_agent` evaluates affordability and cost categories in INR (`₹`) (or user-specified currency).
3. **Draft & Pause** — `itinerary_agent` synthesizes all available specialist outputs into a structured draft itinerary. `human_approval` then pauses the graph and returns the draft and research results to the browser.
4. **Iterative Revisions** — If the user submits feedback with **Request changes** (`approved: false`), `POST /api/travel/approve` resumes the thread and loops back to `supervisor_agent`. Newly requested specialists run (for example, adding `budget_agent` when a budget is introduced in feedback), prior unaffected research is preserved, and a new draft (`Draft v2`, `v3`, …) pauses for review again.
5. **Approval & Export** — When the user clicks **Approve itinerary** (`approved: true`), `final_agent` produces the polished final Markdown response and unlocks the bottom export bar (**Copy** and **Export complete PDF**). Exporting generates one multi-page A4 PDF with separated sections and page numbers.

---

## Agents & MCP Servers

| Component | File / Server | Responsibility |
| --- | --- | --- |
| `supervisor_agent` | `backend.py` | Travel input guardrail, constraint extraction, dynamic agent selection, revision re-planning |
| `flight_agent` | `backend.py` + `aviationstack-mcp` | Airport/airline lookups via `uvx aviationstack-mcp`, route guidance & booking advice |
| `hotel_agent` | `backend.py` + Tavily MCP | Live hotel discovery via `https://mcp.tavily.com/mcp/` with compacted results |
| `weather_agent` | `backend.py` + `custom_weather_mcp_server.py` | Current weather & 5-slot forecast via OpenWeather FastMCP stdio server |
| `budget_agent` | `backend.py` | Cost breakdown, risk areas, money-saving tips, and feasibility in INR (`₹`) |
| `itinerary_agent` | `backend.py` | Synthesizes research + revision history into a reviewable draft itinerary |
| `human_approval_agent` | `backend.py` | Pauses/resumes execution via LangGraph `interrupt()` and `Command(resume=...)` |
| `final_agent` | `backend.py` | Produces the final polished 7-section Markdown travel plan after approval |

---

## API Endpoints

| Method | Path | Description |
| --- | --- | --- |
| `GET` | `/` | Serves the WanderGraph web interface (`templates/index.html`) |
| `POST` | `/api/travel` | Starts a travel planning run (`{ message, thread_id? }`) and pauses at HITL approval |
| `POST` | `/api/travel/approve` | Resumes a paused thread (`{ thread_id, approved, feedback }`) to revise or finalize |
| `GET` | `/health` | Returns API status and enabled orchestration features |

---

## Project Structure

```text
WanderGraph---Multi-agent-trip-planner/
├── app.py                        # FastAPI server and REST routes
├── backend.py                    # LangGraph state, agents, HITL loop, Postgres checkpointer
├── mcp_client.py                 # MultiServerMCPClient setup (Tavily, AviationStack, Weather)
├── custom_weather_mcp_server.py  # Custom FastMCP stdio server backed by OpenWeather API
├── templates/
│   └── index.html                # Minimalist web UI shell, skeleton loader & bottom export bar
├── static/
│   ├── style.css                 # Editorial design system, responsive layout, tables & PDF styles
│   └── script.js                 # State, API integration, approval flow & per-section PDF export
├── evaluation/                   # 50-scenario multi-agent evaluation framework
│   ├── dataset.json              # Realistic travel, revision, guardrail & failure scenarios
│   ├── logger.py                 # Structured trace logger with secret/PII redaction
│   ├── metrics.py                # 6 evaluation metrics & suite aggregation
│   ├── revision_optimizer.py     # Dependency DAG (Baseline vs Optimized comparison)
│   ├── mocks.py                  # Controlled mocks & LangGraph harness (MemorySaver)
│   ├── run_evaluation.py         # CLI runner (JSON, CSV & Markdown report generator)
│   ├── README.md                 # Evaluation guide and metric definitions
│   └── results/                  # Generated reports & metrics artifacts
├── tests/
│   └── test_constraints.py       # Unit tests for travel_dates & travelers constraints
├── requirements.txt              # Python dependencies
├── demo.excalidraw               # Architecture sketch
└── README.md
```

---

## Tech Stack

- **Orchestration:** LangGraph (`1.2.2`), LangChain (`1.3.2`)
- **LLM:** Groq (`openai/gpt-oss-120b` via `langchain-groq`)
- **Tool Protocol:** MCP (`1.28.1`), `langchain-mcp-adapters` (`0.3.0`), FastMCP
- **Live Data:** Tavily MCP, AviationStack MCP (`uvx aviationstack-mcp`), OpenWeather REST API
- **Persistence:** PostgreSQL with `psycopg` + `langgraph-checkpoint-postgres`
- **Backend:** FastAPI, Uvicorn, Jinja2, `nest_asyncio`
- **Frontend:** Vanilla HTML/CSS/JS, `marked`, `DOMPurify`, `html2pdf.js` (`jsPDF` + `html2canvas`)

---

## How to Run Locally

### Prerequisites
- Python **3.11+**
- [`uv`](https://docs.astral.sh/uv/) (used for environment management and running `uvx aviationstack-mcp`)
- A **PostgreSQL** database URL (e.g., Render PostgreSQL)
- API keys for **Groq**, **Tavily**, **OpenWeather**, and **AviationStack**

### 1. Create Virtual Environment
```bash
uv venv --python 3.11
```

### 2. Activate Virtual Environment

**Windows (PowerShell):**
```powershell
.venv\Scripts\activate
```

**Linux / macOS:**
```bash
source .venv/bin/activate
```

### 3. Install Dependencies
```bash
uv pip install -r requirements.txt
```

### 4. Configure Environment Variables
Create a `.env` file in the project root:

```env
GROQ_API_KEY=your_groq_api_key
DATABASE_URL=postgresql://user:password@host:port/dbname
TAVILY_API_KEY=your_tavily_api_key
OPENWEATHER_API_KEY=your_openweather_api_key
AVIATIONSTACK_API_KEY=your_aviationstack_api_key

# Optional (defaults to Delhi, India / DEL in code)
DEFAULT_ORIGIN_IATA=DEL

# Optional LangSmith tracing
LANGSMITH_TRACING=false
LANGSMITH_ENDPOINT=https://api.smith.langchain.com
LANGSMITH_API_KEY=your_langsmith_api_key
LANGSMITH_PROJECT=WanderGraph
```

*(Note: `mcp_client.py` accepts both `AVIATIONSTACK_API_KEY` and `AVIATION_STACK_API_KEY`, and automatically uses the active Python interpreter `sys.executable` to launch `custom_weather_mcp_server.py`.)*

### 5. Verify MCP Connections (Optional)
```bash
python -c "import asyncio; from mcp_client import get_all_tools; asyncio.run(get_all_tools())"
```

### 6. Start the Application
```bash
python app.py
```
Or with Uvicorn directly:
```bash
uvicorn app:app --host 127.0.0.1 --port 8000 --reload
```

Open **http://127.0.0.1:8000** in your browser.

---

## Evaluation & Testing

WanderGraph includes a self-contained **Multi-Agent Evaluation Framework** under `evaluation/` (see [evaluation/README.md](evaluation/README.md)) and unit tests under `tests/`.

### Run the Full 50-Scenario Evaluation
```bash
python -m evaluation.run_evaluation
```
On Windows with the project virtual environment:
```powershell
.venv\Scripts\python.exe -m evaluation.run_evaluation
```
To also run a read-only probe against the real MCP servers (`tavily`, `aviationstack`, `weather`):
```bash
python -m evaluation.run_evaluation --live-probe
```

### Run Unit Tests
```bash
python -m unittest discover -s tests -v
```

### Latest Measured Results (Controlled `simulated` Suite)

> Runs WanderGraph's actual `backend.py` LangGraph workflow with `MemorySaver` and controlled mock LLM/MCP responses for deterministic offline repeatability. Live MCP availability is probed separately with `--live-probe`.

| Metric | Result |
| --- | --- |
| **Scenarios Passed** | `45/50` (`90.0%`) |
| **A. Agent Routing Accuracy** | `90.0%` (Guardrail: `100.0%`, Micro P/R/F1: `0.9938 / 0.9639 / 0.9786`) |
| **B. Constraint Extraction Accuracy** | `100.0%` (`242/242`, including `travel_dates` `5/5` and `travelers` `7/7`) |
| **C. Tool Execution Success Rate (Simulated)** | `96.62%` overall (`100.0%` healthy, `44.44%` fault-injected) |
| **D. Itinerary Completeness** | `100.0%` |
| **E. Revision Success Rate** | `100.0%` (`8/8`) |
| **F. Unnecessary Agent Invocation Rate** | `0.54%` |
| **Revision Efficiency (Dependency DAG)** | `37.5%` agent calls saved (`40 → 25` calls) |

Generated reports are saved in `evaluation/results/` (`evaluation_report.md`, `metrics_summary.json`, `scenario_results.json`, and `scenario_results.csv`).

---

## Notes & Known Limitations

- **AviationStack Free Plan:** Some endpoints (e.g., `list_airports`, `list_airlines`) may return `function_access_restricted` on free tiers, and AviationStack does not provide live ticket fares or future schedules. When unavailable, agents state this clearly and label airfare ranges as approximate estimates.
- **Groq Rate Limits:** On-demand Groq tiers enforce a tokens-per-minute (TPM) limit (`8,000 TPM` on `openai/gpt-oss-120b`). Built-in payload compaction, `reasoning_effort="low"`, and automatic `429` retry/backoff keep requests reliable, though multi-round revisions may occasionally pause briefly between retries.
- **PDF Export:** Uses client-side `html2pdf.js` (`html2canvas` + `jsPDF`). Keep the browser tab open while exporting; each major section starts on a fresh A4 page with running headers and footers.
