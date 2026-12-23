# WanderGraph — Multi-Agent Evaluation Report

- **Generated:** 2026-12-23 19:00:27
- **Dataset Execution Mode:** `simulated` (real WanderGraph LangGraph workflow + controlled mock LLM & MCP tools; `MemorySaver` used instead of live PostgreSQL)
- **Total Scenarios Executed:** 50
- **Passed / Failed:** 45 passed / 5 failed (90.0%)

> **Transparency Note:** The 50-scenario suite uses controlled simulated LLM and MCP responses for deterministic, offline-safe repeatability. Real external API/MCP availability is reported separately under **Live MCP Probe** below (not mixed into simulated success rates).

## Summary Metrics

| Metric | Value | Details |
| --- | --- | --- |
| **A. Agent Routing Accuracy** | **90.0%** | 45/50 exact matches; Guardrail: 100.0% |
| **A. Agent-Selection Precision / Recall** | **0.9938 / 0.9639** | Micro F1: 0.9786 (Macro P/R: 0.9950 / 0.9700) |
| **B. Constraint Extraction Accuracy** | **100.0%** | 242/242 expected fields matched (simulated schema check) |
| **C. Tool Execution Success Rate (Overall, Simulated)** | **96.62%** | 143/148 calls (Healthy: 100.0%, Fault-injected: 44.44%) |
| **D. Itinerary Completeness** | **100.0%** | Average required-section coverage across 50 scenarios |
| **E. Revision Success Rate** | **100.0%** | 8/8 revision scenarios applied & preserved constraints |
| **F. Unnecessary Agent Invocation Rate** | **0.54%** | 1/184 invoked specialist calls were not required |
| **Revision Efficiency (Calls Saved)** | **37.5%** | Baseline: 40 calls vs Optimized: 25 calls (15 saved) |
| **Average Execution Time** | **18.75 ms** | Simulated local workflow overhead (excludes real Groq/MCP network latency) |

## Results by Scenario Category

| Category | Total | Passed | Failed |
| --- | --- | --- | --- |
| `budget_constrained` | 7 | 3 | 4 |
| `complex_multi_agent` | 12 | 11 | 1 |
| `invalid_or_unsafe` | 4 | 4 | 0 |
| `itinerary_revision` | 8 | 8 | 0 |
| `mcp_tool_failure` | 4 | 4 | 0 |
| `missing_information` | 7 | 7 | 0 |
| `simple_single_domain` | 8 | 8 | 0 |

## Constraint Extraction Breakdown (Metric B)

| Field | Accuracy | Matched / Total | Missing from `backend.py` Schema |
| --- | --- | --- | --- |
| `budget` | 100.0% | 29/29 | 0 |
| `currency` | 100.0% | 46/46 | 0 |
| `destination` | 100.0% | 43/43 | 0 |
| `duration` | 100.0% | 35/35 | 0 |
| `origin` | 100.0% | 46/46 | 0 |
| `special_preferences` | 100.0% | 17/17 | 0 |
| `travel_dates` | 100.0% | 5/5 | 0 |
| `travel_style` | 100.0% | 14/14 | 0 |
| `travelers` | 100.0% | 7/7 | 0 |

## Revision Efficiency: Baseline vs Optimized (Dependency DAG)

Formula: `Agent Calls Saved (%) = ((Baseline Agent Calls - Optimized Agent Calls) / Baseline Agent Calls) × 100`

| Scenario | Changed Fields | Baseline Calls | Optimized Calls | Saved (%) | Reused Agents | Correctness Verified |
| --- | --- | --- | --- | --- | --- | --- |
| `REV-01` | `budget` | 5 | 3 | 40.0% | flight_agent, weather_agent | Yes |
| `REV-02` | `dates` | 5 | 5 | 0.0% | none | Yes |
| `REV-03` | `destination` | 5 | 5 | 0.0% | none | Yes |
| `REV-04` | `origin` | 5 | 3 | 40.0% | hotel_agent, weather_agent | Yes |
| `REV-05` | `travel_style, special_preferences` | 5 | 3 | 40.0% | flight_agent, weather_agent | Yes |
| `REV-06` | `activities` | 5 | 1 | 80.0% | flight_agent, hotel_agent, weather_agent, budget_agent | Yes |
| `REV-07` | `weather_request` | 5 | 2 | 60.0% | flight_agent, hotel_agent, budget_agent | Yes |
| `REV-08` | `budget, activities` | 5 | 3 | 40.0% | flight_agent, weather_agent | Yes |

## Live MCP Probe (External Services)

- **Not executed** in this run. Run `python -m evaluation.run_evaluation --live-probe` to check real MCP endpoints.

## Failed Scenarios & Findings

- **`CMP-06`** (`complex_multi_agent`): routing mismatch (expected=['flight_agent', 'hotel_agent', 'itinerary_agent'], selected=['flight_agent', 'hotel_agent', 'budget_agent', 'itinerary_agent'])
- **`BUD-04`** (`budget_constrained`): routing mismatch (expected=['flight_agent', 'hotel_agent', 'budget_agent', 'itinerary_agent'], selected=['budget_agent', 'itinerary_agent'])
- **`BUD-05`** (`budget_constrained`): routing mismatch (expected=['flight_agent', 'hotel_agent', 'budget_agent', 'itinerary_agent'], selected=['hotel_agent', 'budget_agent', 'itinerary_agent'])
- **`BUD-06`** (`budget_constrained`): routing mismatch (expected=['flight_agent', 'hotel_agent', 'budget_agent', 'itinerary_agent'], selected=['hotel_agent', 'budget_agent', 'itinerary_agent'])
- **`BUD-07`** (`budget_constrained`): routing mismatch (expected=['flight_agent', 'hotel_agent', 'budget_agent', 'itinerary_agent'], selected=['budget_agent', 'itinerary_agent'])

## Key Improvement Suggestions

1. **Extend `trip_constraints` schema in `backend.py`:** Add `dates` and `travelers` to `_empty_constraints()` and `supervisor_prompt` so explicit travel dates and group sizes are extracted and passed to flight, hotel, weather, and budget agents.
2. **Adopt dependency-based invalidation in production `backend.py`:** Integrate `evaluation/revision_optimizer.py`'s DAG logic (`compute_affected_agents`) directly into `supervisor_agent` so revisions deterministically skip unaffected specialists while preserving indirect dependencies (e.g., `flight_agent`/`hotel_agent` → `budget_agent` → `itinerary_agent`).
3. **Add explicit clarification response mode:** For vague queries missing `destination`, skip specialist drafting and return a focused clarifying question instead of calling `itinerary_agent` with generic placeholders.
4. **Address AviationStack free-tier restriction:** Pair or replace restricted `list_airports`/`list_airlines` MCP calls with a pricing-capable flight API or search fallback so live flight data works reliably.
5. **Evaluate real LLM quality periodically:** Keep this offline suite for fast CI regressions, and run a smaller live Groq evaluation slice when tuning prompts or switching models.
