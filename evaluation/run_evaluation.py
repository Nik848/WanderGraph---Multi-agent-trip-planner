"""Automated CLI runner for the WanderGraph Multi-Agent Evaluation Framework.

Usage:
    python -m evaluation.run_evaluation
    python -m evaluation.run_evaluation --live-probe
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import json
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from evaluation.logger import redact_secrets
from evaluation.metrics import (
    aggregate_metrics,
    evaluate_completeness,
    evaluate_constraints,
    evaluate_revision,
    evaluate_routing,
)
from evaluation.mocks import execute_simulated_scenario, load_backend_with_memory_checkpointer
from evaluation.revision_optimizer import (
    AGENT_ORDER,
    aggregate_revision_efficiency,
    compare_revision_strategies,
)


EVAL_DIR = Path(__file__).resolve().parent
DATASET_PATH = EVAL_DIR / "dataset.json"
RESULTS_DIR = EVAL_DIR / "results"


def _run_live_mcp_probe() -> dict[str, Any]:
    """Optional read-only connectivity probe against real MCP servers.

    Clearly separates REAL external service status from simulated evaluation results.
    """
    probe: dict[str, Any] = {
        "execution_mode": "live",
        "timestamp": datetime.now().isoformat(timespec="seconds"),
        "servers": {},
    }
    try:
        import mcp_client  # noqa: PLC0415
    except Exception as exc:
        probe["error"] = f"Could not import mcp_client: {type(exc).__name__}: {exc}"
        return probe

    async def _check():
        for server_name, tool_name, args in [
            ("tavily", "tavily_search", {"query": "best hotels in Tokyo 2026"}),
            ("aviationstack", "list_airports", {}),
            ("weather", "get_current_weather", {"city": "Tokyo"}),
        ]:
            start = time.perf_counter()
            try:
                tool = await mcp_client._get_server_tool(server_name, tool_name)
                result = await tool.ainvoke(args)
                latency_ms = round((time.perf_counter() - start) * 1000.0, 2)
                text = mcp_client._extract_mcp_text(result)
                is_api_err = (
                    '"ok": false' in text.lower()
                    or "function_access_restricted" in text.lower()
                    or "api_error" in text.lower()
                )
                probe["servers"][server_name] = {
                    "tool": tool_name,
                    "status": "failed" if is_api_err else "success",
                    "latency_ms": latency_ms,
                    "error": redact_secrets(text[:240]) if is_api_err else "",
                }
            except Exception as exc:
                latency_ms = round((time.perf_counter() - start) * 1000.0, 2)
                probe["servers"][server_name] = {
                    "tool": tool_name,
                    "status": "failed",
                    "latency_ms": latency_ms,
                    "error": redact_secrets(f"{type(exc).__name__}: {exc}")[:240],
                }

    asyncio.run(_check())
    return probe


def _save_csv(records: list[dict[str, Any]], path: Path) -> None:
    fieldnames = [
        "id",
        "category",
        "passed",
        "execution_mode",
        "routing_exact_match",
        "routing_precision",
        "routing_recall",
        "constraint_accuracy_pct",
        "completeness_pct",
        "revision_success",
        "unnecessary_calls",
        "total_specialist_calls",
        "tool_calls",
        "tool_failures",
        "total_time_ms",
        "expected_agents",
        "selected_agents",
        "missing_sections",
    ]
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for r in records:
            tools = r["trace"]["tool_executions"]
            writer.writerow(
                {
                    "id": r["id"],
                    "category": r["category"],
                    "passed": r["passed"],
                    "execution_mode": r["trace"]["execution_mode"],
                    "routing_exact_match": r["routing"]["exact_match"],
                    "routing_precision": r["routing"]["precision"],
                    "routing_recall": r["routing"]["recall"],
                    "constraint_accuracy_pct": r["constraints"]["accuracy"],
                    "completeness_pct": r["completeness"]["score_pct"],
                    "revision_success": r["revision"]["success"] if r.get("revision") else "",
                    "unnecessary_calls": r["routing"]["unnecessary_calls"],
                    "total_specialist_calls": r["routing"]["total_calls"],
                    "tool_calls": len(tools),
                    "tool_failures": sum(1 for t in tools if t["status"] != "success"),
                    "total_time_ms": r["trace"]["total_execution_time_ms"],
                    "expected_agents": ",".join(r["expected_agents"]),
                    "selected_agents": ",".join(r["trace"]["selected_agents"]),
                    "missing_sections": ",".join(r["completeness"]["missing"]),
                }
            )


def _render_markdown_report(
    summary: dict[str, Any],
    records: list[dict[str, Any]],
    live_probe: dict[str, Any] | None = None,
) -> str:
    s = summary["scenarios_summary"]
    ra = summary["A_agent_routing"]
    ce = summary["B_constraint_extraction"]
    te = summary["C_tool_execution"]
    dc = summary["D_itinerary_completeness"]
    rs = summary["E_revision_success"]
    ua = summary["F_unnecessary_agent_invocation"]
    re_eff = summary["revision_efficiency"]
    perf = summary["performance"]

    lines: list[str] = [
        "# WanderGraph — Multi-Agent Evaluation Report",
        "",
        f"- **Generated:** {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        f"- **Dataset Execution Mode:** `simulated` (real WanderGraph LangGraph workflow + controlled mock LLM & MCP tools; `MemorySaver` used instead of live PostgreSQL)",
        f"- **Total Scenarios Executed:** {s['total']}",
        f"- **Passed / Failed:** {s['passed']} passed / {s['failed']} failed ({s['pass_rate_pct']}%)",
        "",
        "> **Transparency Note:** The 50-scenario suite uses controlled simulated LLM and MCP responses for deterministic, offline-safe repeatability. Real external API/MCP availability is reported separately under **Live MCP Probe** below (not mixed into simulated success rates).",
        "",
        "## Summary Metrics",
        "",
        "| Metric | Value | Details |",
        "| --- | --- | --- |",
        f"| **A. Agent Routing Accuracy** | **{ra['routing_accuracy_pct']}%** | {ra['exact_matches']}/{s['total']} exact matches; Guardrail: {ra['guardrail_accuracy_pct']}% |",
        f"| **A. Agent-Selection Precision / Recall** | **{ra['micro_precision']:.4f} / {ra['micro_recall']:.4f}** | Micro F1: {ra['micro_f1']:.4f} (Macro P/R: {ra['macro_precision']:.4f} / {ra['macro_recall']:.4f}) |",
        f"| **B. Constraint Extraction Accuracy** | **{ce['overall_accuracy_pct']}%** | {ce['matched_fields']}/{ce['total_expected_fields']} expected fields matched (simulated schema check) |",
        f"| **C. Tool Execution Success Rate (Overall, Simulated)** | **{te['overall']['success_rate_pct']}%** | {te['overall']['successful_calls']}/{te['overall']['total_calls']} calls (Healthy: {te['healthy_scenarios']['success_rate_pct']}%, Fault-injected: {te['fault_injection_scenarios']['success_rate_pct']}%) |",
        f"| **D. Itinerary Completeness** | **{dc['average_completeness_pct']}%** | Average required-section coverage across {dc['scenarios_evaluated']} scenarios |",
        f"| **E. Revision Success Rate** | **{rs['revision_success_rate_pct']}%** | {rs['successful_revisions']}/{rs['total_revision_scenarios']} revision scenarios applied & preserved constraints |",
        f"| **F. Unnecessary Agent Invocation Rate** | **{ua['unnecessary_invocation_rate_pct']}%** | {ua['unnecessary_calls']}/{ua['total_invoked_calls']} invoked specialist calls were not required |",
        f"| **Revision Efficiency (Calls Saved)** | **{re_eff['agent_calls_saved_pct']}%** | Baseline: {re_eff['baseline_total_agent_calls']} calls vs Optimized: {re_eff['optimized_total_agent_calls']} calls ({re_eff['total_calls_saved']} saved) |",
        f"| **Average Execution Time** | **{perf['avg_execution_time_ms']:.2f} ms** | Simulated local workflow overhead (excludes real Groq/MCP network latency) |",
        "",
        "## Results by Scenario Category",
        "",
        "| Category | Total | Passed | Failed |",
        "| --- | --- | --- | --- |",
    ]

    for cat, stats in sorted(s["by_category"].items()):
        lines.append(f"| `{cat}` | {stats['total']} | {stats['passed']} | {stats['failed']} |")

    lines.extend([
        "",
        "## Constraint Extraction Breakdown (Metric B)",
        "",
        "| Field | Accuracy | Matched / Total | Missing from `backend.py` Schema |",
        "| --- | --- | --- | --- |",
    ])
    for field, st in ce["per_field"].items():
        lines.append(
            f"| `{field}` | {st['accuracy_pct']}% | {st['matched']}/{st['total']} | {st['schema_missing_count']} |"
        )

    lines.extend([
        "",
        "## Revision Efficiency: Baseline vs Optimized (Dependency DAG)",
        "",
        "Formula: `Agent Calls Saved (%) = ((Baseline Agent Calls - Optimized Agent Calls) / Baseline Agent Calls) × 100`",
        "",
        "| Scenario | Changed Fields | Baseline Calls | Optimized Calls | Saved (%) | Reused Agents | Correctness Verified |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ])
    for item in re_eff["per_scenario"]:
        reused = ", ".join(item["reused_agents"]) or "none"
        lines.append(
            f"| `{item['scenario_id']}` | `{', '.join(item['changed_fields'])}` | "
            f"{item['baseline_calls']} | {item['optimized_calls']} | {item['calls_saved_pct']}% | "
            f"{reused} | {'Yes' if item['correctness_verified'] else 'No'} |"
        )

    lines.extend([
        "",
        "## Live MCP Probe (External Services)",
        "",
    ])
    if live_probe is None:
        lines.append("- **Not executed** in this run. Run `python -m evaluation.run_evaluation --live-probe` to check real MCP endpoints.")
    elif "error" in live_probe:
        lines.append(f"- **Error:** `{live_probe['error']}`")
    else:
        lines.extend([
            f"- **Probed at:** `{live_probe['timestamp']}` (`execution_mode=live`)",
            "",
            "| Server | Tool | Status | Latency (ms) | Error |",
            "| --- | --- | --- | --- | --- |",
        ])
        for srv, info in live_probe["servers"].items():
            err = (info["error"] or "—").replace("|", "\\|")
            lines.append(f"| `{srv}` | `{info['tool']}` | **{info['status']}** | {info['latency_ms']} | {err} |")

    failed_records = [r for r in records if not r["passed"]]
    lines.extend(["", "## Failed Scenarios & Findings", ""])
    if not failed_records:
        lines.append("All scenarios passed their scenario-level checks.")
    else:
        for r in failed_records:
            reasons: list[str] = []
            if not r["routing"]["exact_match"]:
                reasons.append(
                    f"routing mismatch (expected={r['expected_agents']}, selected={r['trace']['selected_agents']})"
                )
            failed_fields = [
                k for k, v in r["constraints"]["details"].items() if not v["matched"]
            ]
            if failed_fields:
                reasons.append(f"missed constraints={failed_fields}")
            if r["completeness"]["missing"]:
                reasons.append(f"missing sections={r['completeness']['missing']}")
            if r.get("revision") and not r["revision"]["success"]:
                reasons.append("revision checks failed")
            if r["trace"]["error"]:
                reasons.append(f"runtime error={r['trace']['error']}")
            lines.append(f"- **`{r['id']}`** (`{r['category']}`): " + "; ".join(reasons))

    lines.extend([
        "",
        "## Key Improvement Suggestions",
        "",
        "1. **Extend `trip_constraints` schema in `backend.py`:** Add `dates` and `travelers` to `_empty_constraints()` and `supervisor_prompt` so explicit travel dates and group sizes are extracted and passed to flight, hotel, weather, and budget agents.",
        "2. **Adopt dependency-based invalidation in production `backend.py`:** Integrate `evaluation/revision_optimizer.py`'s DAG logic (`compute_affected_agents`) directly into `supervisor_agent` so revisions deterministically skip unaffected specialists while preserving indirect dependencies (e.g., `flight_agent`/`hotel_agent` → `budget_agent` → `itinerary_agent`).",
        "3. **Add explicit clarification response mode:** For vague queries missing `destination`, skip specialist drafting and return a focused clarifying question instead of calling `itinerary_agent` with generic placeholders.",
        "4. **Address AviationStack free-tier restriction:** Pair or replace restricted `list_airports`/`list_airlines` MCP calls with a pricing-capable flight API or search fallback so live flight data works reliably.",
        "5. **Evaluate real LLM quality periodically:** Keep this offline suite for fast CI regressions, and run a smaller live Groq evaluation slice when tuning prompts or switching models.",
        "",
    ])
    return "\n".join(lines)


def run_evaluation(live_probe_enabled: bool = False) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    scenarios: list[dict[str, Any]] = json.loads(DATASET_PATH.read_text(encoding="utf-8"))
    backend_mod = load_backend_with_memory_checkpointer()

    records: list[dict[str, Any]] = []
    revision_comparisons = []

    for scenario in scenarios:
        trace, serialized, initial_snapshot = execute_simulated_scenario(backend_mod, scenario)

        # Count only specialist agents (exclude orchestrator nodes supervisor / final_agent / guardrail_blocked)
        specialist_invoked = [a for a in trace.invoked_agents if a in AGENT_ORDER]
        expected_agents = list(scenario.get("expected_agents") or [])

        routing = evaluate_routing(
            expected_agents=expected_agents,
            selected_agents=trace.selected_agents,
            invoked_agents=specialist_invoked,
            expected_allowed=bool(scenario.get("expected_guardrail_allowed", True)),
            actual_allowed=trace.guardrail_allowed,
        )
        constraints = evaluate_constraints(
            expected=scenario.get("expected_constraints") or {},
            actual=trace.extracted_constraints,
        )
        completeness = evaluate_completeness(
            expected_sections=scenario.get("expected_sections") or [],
            output_text=trace.final_output,
            state_snapshot=serialized,
        )

        revision_eval = None
        if scenario["category"] == "itinerary_revision":
            rev_cmp = compare_revision_strategies(scenario)
            revision_comparisons.append(rev_cmp)
            revision_eval = evaluate_revision(
                scenario=scenario,
                initial_constraints=(initial_snapshot or {}).get("trip_constraints", {}),
                revised_constraints=trace.extracted_constraints,
                revised_output=trace.final_output,
                revision_count=int(serialized.get("revision_count") or 0),
                budget_results_after=str(serialized.get("budget_results") or ""),
            )

        # Scenario passes if guardrail+routing matched, no unexpected crash,
        # completeness >= 100%, constraints fully matched, and revision succeeded (when applicable).
        passed = (
            not trace.error
            and routing["exact_match"]
            and (constraints["accuracy"] is None or constraints["accuracy"] == 100.0)
            and (completeness["score_pct"] is None or completeness["score_pct"] == 100.0)
            and (revision_eval is None or revision_eval["success"])
        )

        records.append(
            {
                "id": scenario["id"],
                "category": scenario["category"],
                "description": scenario.get("description", ""),
                "user_query": scenario["user_query"],
                "expected_agents": expected_agents,
                "expected_clarifications": scenario.get("expected_clarifications", []),
                "passed": passed,
                "routing": routing,
                "constraints": constraints,
                "completeness": completeness,
                "revision": revision_eval,
                "trace": trace.to_dict(),
            }
        )

    revision_efficiency = aggregate_revision_efficiency(revision_comparisons)
    summary = aggregate_metrics(records, revision_efficiency)

    live_probe = _run_live_mcp_probe() if live_probe_enabled else None
    if live_probe is not None:
        summary["live_mcp_probe"] = live_probe

    # Save artifacts
    (RESULTS_DIR / "scenario_results.json").write_text(
        json.dumps(records, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    (RESULTS_DIR / "metrics_summary.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    report_md = _render_markdown_report(summary, records, live_probe=live_probe)
    (RESULTS_DIR / "evaluation_report.md").write_text(report_md, encoding="utf-8")

    csv_path = RESULTS_DIR / "scenario_results.csv"
    try:
        _save_csv(records, csv_path)
    except PermissionError:
        alt_csv = RESULTS_DIR / f"scenario_results_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv"
        _save_csv(records, alt_csv)
        print(f"Note: {csv_path.name} is locked/open; saved CSV to {alt_csv.name} instead.")

    return summary, records


def main() -> None:
    parser = argparse.ArgumentParser(description="Run WanderGraph Multi-Agent Evaluation")
    parser.add_argument(
        "--live-probe",
        action="store_true",
        help="Also run a lightweight read-only probe against real MCP servers.",
    )
    args = parser.parse_args()

    summary, _ = run_evaluation(live_probe_enabled=args.live_probe)
    s = summary["scenarios_summary"]
    ra = summary["A_agent_routing"]
    ce = summary["B_constraint_extraction"]
    te = summary["C_tool_execution"]
    dc = summary["D_itinerary_completeness"]
    rs = summary["E_revision_success"]
    ua = summary["F_unnecessary_agent_invocation"]
    re_eff = summary["revision_efficiency"]

    print("\n=== WanderGraph Evaluation Complete (simulated suite) ===")
    print(f"Scenarios:                     {s['passed']}/{s['total']} passed ({s['pass_rate_pct']}%)")
    print(f"A. Agent Routing Accuracy:     {ra['routing_accuracy_pct']}% (P={ra['micro_precision']:.4f}, R={ra['micro_recall']:.4f}, F1={ra['micro_f1']:.4f})")
    print(f"B. Constraint Extraction Acc:  {ce['overall_accuracy_pct']}% ({ce['matched_fields']}/{ce['total_expected_fields']})")
    print(f"C. Tool Success Rate (sim):    {te['overall']['success_rate_pct']}% (healthy={te['healthy_scenarios']['success_rate_pct']}%, fault-inj={te['fault_injection_scenarios']['success_rate_pct']}%)")
    print(f"D. Itinerary Completeness:     {dc['average_completeness_pct']}%")
    print(f"E. Revision Success Rate:      {rs['revision_success_rate_pct']}%")
    print(f"F. Unnecessary Agent Rate:     {ua['unnecessary_invocation_rate_pct']}%")
    print(f"Revision Efficiency (Saved):   {re_eff['agent_calls_saved_pct']}% ({re_eff['baseline_total_agent_calls']} -> {re_eff['optimized_total_agent_calls']} calls)")
    print(f"Reports saved to:              {RESULTS_DIR}")


if __name__ == "__main__":
    main()
