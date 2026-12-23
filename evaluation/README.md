# WanderGraph Evaluation Framework

A lightweight, reproducible evaluation suite for WanderGraph's LangGraph multi-agent workflow (`supervisor`, `guardrail_blocked`, `flight_agent`, `hotel_agent`, `weather_agent`, `budget_agent`, `itinerary_agent`, `human_approval`, and `final_agent`).

## Quick Start

Run the full 50-scenario evaluation with one command:

```bash
python -m evaluation.run_evaluation
```

*(If using the project virtual environment on Windows PowerShell: `.venv\Scripts\python.exe -m evaluation.run_evaluation`.)*

To also run a read-only connectivity probe against the real MCP servers (`tavily`, `aviationstack`, `weather`):

```bash
python -m evaluation.run_evaluation --live-probe
```

## How It Works

- Loads WanderGraph's **actual** `backend.py` agents, state schema, routing functions, and `interrupt()` HITL loop using `MemorySaver` in place of PostgreSQL (no production code changes and no DB mutations).
- Executes all **50 scenarios** in `evaluation/dataset.json` covering single-domain requests, complex multi-agent trips, missing information, budget-constrained trips, itinerary revisions, invalid/unsafe prompts, and simulated MCP failures.
- Uses **controlled mocks** (`evaluation/mocks.py`) for deterministic offline repeatability and **redacts secrets** in `evaluation/logger.py`.
- Clearly distinguishes **`simulated`** dataset results from **`live`** MCP probe status.

## Metrics

| Metric | Meaning |
| --- | --- |
| **A. Agent Routing Accuracy** | Exact-match routing %, guardrail accuracy %, and agent-selection precision, recall, and F1. |
| **B. Constraint Extraction Accuracy** | Field-level match % across `destination`, `origin`, `duration`, `budget`, `currency`, `dates`, `travelers`, `travel_style`, and `special_preferences`. Flags fields missing from `backend.py`'s schema. |
| **C. Tool Execution Success Rate** | Tracks MCP call status, latency, and errors — separated into healthy scenarios, intentional fault-injection scenarios, and overall. |
| **D. Itinerary Completeness** | Percentage of required sections present in the output (transportation, accommodation, weather, daily itinerary, activities, budget, clarification, or guardrail block). |
| **E. Revision Success Rate** | Verifies revision feedback updates target constraints/research while preserving unrelated prior constraints. |
| **F. Unnecessary Agent Invocation Rate** | Percentage of specialist agent invocations that were not required by the scenario. |
| **Revision Efficiency** | Compares **Baseline** (rerun all relevant agents) vs **Optimized** (dependency-DAG invalidation with indirect dependencies): `((Baseline - Optimized) / Baseline) × 100`. |

## Generated Reports

All outputs are written to `evaluation/results/`:

- `evaluation_report.md` — Readable summary, breakdowns, failure analysis, and improvement suggestions
- `metrics_summary.json` — Aggregated metrics and revision efficiency data
- `scenario_results.json` — Full per-scenario results and redacted execution traces
- `scenario_results.csv` — Spreadsheet-friendly per-scenario table
