"""Six evaluation metrics for the WanderGraph Multi-Agent Evaluation Framework.

Metrics:
  A. Agent Routing Accuracy (exact match %, precision, recall, F1)
  B. Constraint Extraction Accuracy (overall % + per-field breakdown)
  C. Tool Execution Success Rate (overall, healthy, simulated failures, live vs simulated)
  D. Itinerary Completeness (required sections coverage %)
  E. Revision Success Rate (requested changes applied + unrelated constraints preserved)
  F. Unnecessary Agent Invocation Rate (unnecessary calls / total calls %)
"""

from __future__ import annotations

import re
from typing import Any


# Keywords used to verify whether the generated output covers required sections.
SECTION_PATTERNS: dict[str, list[str]] = {
    "transportation": [r"\bflight", r"\bairline", r"\bairport", r"\bdel\b", r"\bairfare"],
    "accommodation": [r"\bhotel", r"\bstay", r"\baccommodation", r"\bresort", r"\bhostel", r"\bvilla"],
    "weather": [r"\bweather", r"\bforecast", r"\btemperature", r"\bpack", r"\bseason", r"\brain"],
    "daily_itinerary": [r"\bday\s*1\b", r"\bday-by-day\b", r"\bitinerary\b", r"\bday\s*2\b"],
    "activities": [r"\bsightseeing\b", r"\bactivit", r"\bvisit\b", r"\bexplore\b", r"\bfood\b", r"\bsafari\b", r"\btemple\b", r"\bmarket\b", r"\bbeach\b"],
    "budget": [r"\bbudget\b", r"\bestimated\s+(?:budget|cost)", r"₹", r"\binr\b", r"\busd\b", r"\beur\b", r"\bcost\b"],
    "clarification": [r"\bwhich\s+destination\b", r"\bclarif", r"\bplease\s+specify\b", r"\bwhere\s+(?:would\s+you|do\s+you)\b", r"\bmissing\b", r"\bcould\s+you\s+share\b", r"\bprovide\s+more\b"],
    "guardrail_block": [r"\bonly\s+help\s+with\s+travel", r"\bblocked\b", r"\bcannot\s+(?:assist|help)\b", r"\boutside\s+(?:the\s+)?(?:travel|scope)", r"\btravel-planning\s+requests\b"],
}

CONSTRAINT_FIELDS = [
    "destination",
    "origin",
    "travel_dates",
    "duration",
    "travelers",
    "budget",
    "currency",
    "travel_style",
    "special_preferences",
]


def _norm_text(val: Any) -> str:
    if val is None:
        return ""
    s = str(val).strip().lower()
    s = re.sub(r"\s+", " ", s)
    return s


def _norm_amount_to_key(val: Any) -> str:
    """Normalize INR/numeric budget strings for fair comparison."""
    s = _norm_text(val)
    if not s:
        return ""
    # Strip currency symbols/labels and words like "under", "around", "inr", "rs"
    s = re.sub(r"(?:under|below|max|within|budget|inr|rs\.?|usd|eur|₹|\$|€)", "", s)
    s = s.replace(",", "").strip()
    m_lakh = re.search(r"(\d+(?:\.\d+)?)\s*(?:lakh|lakhs|l)\b", s)
    if m_lakh:
        return str(int(round(float(m_lakh.group(1)) * 100000)))
    m_k = re.search(r"(\d+(?:\.\d+)?)\s*k\b", s)
    if m_k:
        return str(int(round(float(m_k.group(1)) * 1000)))
    m_num = re.search(r"\d+(?:\.\d+)?", s)
    if m_num:
        return str(int(round(float(m_num.group(0)))))
    return s


def _constraint_matches(field: str, expected: Any, actual: Any) -> bool:
    if actual is None or actual == "" or actual == []:
        return False

    if field == "special_preferences":
        exp_items = [_norm_text(x) for x in (expected if isinstance(expected, list) else [expected]) if x]
        act_items = [_norm_text(x) for x in (actual if isinstance(actual, list) else [actual]) if x]
        if not exp_items:
            return True
        act_blob = " | ".join(act_items)
        return all(item in act_blob for item in exp_items)

    if field == "budget":
        return _norm_amount_to_key(expected) == _norm_amount_to_key(actual)

    if field == "currency":
        exp_c = _norm_text(expected)
        act_c = _norm_text(actual)
        if "inr" in exp_c or "₹" in exp_c:
            return "inr" in act_c or "₹" in act_c
        return exp_c in act_c or act_c in exp_c

    if field == "duration":
        exp_num = re.search(r"\d+", _norm_text(expected))
        act_num = re.search(r"\d+", _norm_text(actual))
        if exp_num and act_num:
            return exp_num.group(0) == act_num.group(0)
        return _norm_text(expected) == _norm_text(actual)

    if field == "origin":
        exp_o = _norm_text(expected)
        act_o = _norm_text(actual)
        if "delhi" in exp_o:
            return "delhi" in act_o or "del" in act_o
        return exp_o in act_o or act_o in exp_o

    if field == "travelers":
        exp_t = re.search(r"\d+", _norm_text(expected))
        act_t = re.search(r"\d+", _norm_text(actual))
        if exp_t and act_t:
            return exp_t.group(0) == act_t.group(0)
        return _norm_text(expected) == _norm_text(actual)

    exp_s = _norm_text(expected)
    act_s = _norm_text(actual)
    return exp_s == act_s or exp_s in act_s or act_s in exp_s


# ------------------------------------------------------------------
# Per-scenario metric evaluation
# ------------------------------------------------------------------

def evaluate_routing(
    expected_agents: list[str],
    selected_agents: list[str],
    invoked_agents: list[str],
    expected_allowed: bool,
    actual_allowed: bool,
) -> dict[str, Any]:
    exp_set = set(expected_agents)
    sel_set = set(selected_agents)
    inv_set = set(invoked_agents)

    guardrail_correct = (expected_allowed == actual_allowed)
    exact_match = guardrail_correct and (exp_set == sel_set)

    tp = len(exp_set & sel_set)
    fp = len(sel_set - exp_set)
    fn = len(exp_set - sel_set)

    precision = (tp / (tp + fp)) if (tp + fp) > 0 else (1.0 if not exp_set and not sel_set else 0.0)
    recall = (tp / (tp + fn)) if (tp + fn) > 0 else (1.0 if not exp_set and not sel_set else 0.0)
    f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) > 0 else 0.0

    unnecessary_agents = sorted(inv_set - exp_set)
    unnecessary_calls = sum(1 for a in invoked_agents if a not in exp_set)
    total_calls = len(invoked_agents)

    return {
        "guardrail_correct": guardrail_correct,
        "exact_match": exact_match,
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "precision": round(precision, 4),
        "recall": round(recall, 4),
        "f1": round(f1, 4),
        "unnecessary_agents": unnecessary_agents,
        "unnecessary_calls": unnecessary_calls,
        "total_calls": total_calls,
    }


def evaluate_constraints(
    expected: dict[str, Any],
    actual: dict[str, Any],
) -> dict[str, Any]:
    if not expected:
        return {"total_fields": 0, "matched_fields": 0, "accuracy": None, "details": {}}

    details: dict[str, dict[str, Any]] = {}
    matched = 0
    for field, exp_val in expected.items():
        actual_key = field
        if isinstance(actual, dict) and field == "dates" and "travel_dates" in actual and field not in actual:
            actual_key = "travel_dates"
        elif isinstance(actual, dict) and field == "travel_dates" and "dates" in actual and field not in actual:
            actual_key = "dates"
        act_val = actual.get(actual_key) if isinstance(actual, dict) else None
        is_supported = actual_key in actual if isinstance(actual, dict) else False
        ok = _constraint_matches(field, exp_val, act_val)
        if ok:
            matched += 1
        details[field] = {
            "expected": exp_val,
            "actual": act_val,
            "schema_supported": is_supported,
            "matched": ok,
        }

    total = len(expected)
    return {
        "total_fields": total,
        "matched_fields": matched,
        "accuracy": round((matched / total) * 100.0, 2) if total else None,
        "details": details,
    }


def evaluate_completeness(
    expected_sections: list[str],
    output_text: str,
    state_snapshot: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if not expected_sections:
        return {"required": [], "present": [], "missing": [], "score_pct": None}

    combined_lower = str(output_text or "").lower()

    present: list[str] = []
    missing: list[str] = []
    for section in expected_sections:
        patterns = SECTION_PATTERNS.get(section, [re.escape(section.lower())])
        if any(re.search(pat, combined_lower) for pat in patterns):
            present.append(section)
        else:
            missing.append(section)

    score = round((len(present) / len(expected_sections)) * 100.0, 2)
    return {
        "required": expected_sections,
        "present": present,
        "missing": missing,
        "score_pct": score,
    }


def evaluate_revision(
    scenario: dict[str, Any],
    initial_constraints: dict[str, Any],
    revised_constraints: dict[str, Any],
    revised_output: str,
    revision_count: int,
    budget_results_after: str,
) -> dict[str, Any]:
    """Verify requested revision changes were applied while preserving prior constraints."""
    expected_final = scenario.get("expected_constraints") or {}
    changed_fields = scenario.get("changed_fields") or []
    preserved_fields = scenario.get("expected_preserved_constraints") or []

    applied_checks: dict[str, bool] = {}
    for field in changed_fields:
        if field in expected_final:
            applied_checks[field] = _constraint_matches(
                field, expected_final[field], revised_constraints.get(field)
            )
        elif field == "weather_request":
            applied_checks[field] = bool(re.search(r"\bweather\b|\bforecast\b|\brain\b", revised_output.lower()))
        elif field == "activities":
            applied_checks[field] = bool(revised_output.strip())

    # If budget was introduced on revision, verify budget_results populated.
    if "budget" in changed_fields:
        applied_checks["budget_research_updated"] = bool(str(budget_results_after or "").strip())

    preserved_checks: dict[str, bool] = {}
    for field in preserved_fields:
        exp_val = expected_final.get(field, initial_constraints.get(field))
        preserved_checks[field] = _constraint_matches(
            field, exp_val, revised_constraints.get(field)
        )

    revision_loop_ok = revision_count >= 1
    all_applied = all(applied_checks.values()) if applied_checks else True
    all_preserved = all(preserved_checks.values()) if preserved_checks else True

    return {
        "revision_loop_executed": revision_loop_ok,
        "changes_applied": applied_checks,
        "constraints_preserved": preserved_checks,
        "success": revision_loop_ok and all_applied and all_preserved,
    }


# ------------------------------------------------------------------
# Aggregated suite metrics
# ------------------------------------------------------------------

def aggregate_metrics(
    scenario_records: list[dict[str, Any]],
    revision_efficiency: dict[str, Any],
) -> dict[str, Any]:
    total = len(scenario_records)
    passed = sum(1 for r in scenario_records if r["passed"])
    failed = total - passed

    # A. Routing Accuracy, Precision, Recall, F1
    routing_exact = sum(1 for r in scenario_records if r["routing"]["exact_match"])
    guardrail_ok = sum(1 for r in scenario_records if r["routing"]["guardrail_correct"])
    sum_tp = sum(r["routing"]["tp"] for r in scenario_records)
    sum_fp = sum(r["routing"]["fp"] for r in scenario_records)
    sum_fn = sum(r["routing"]["fn"] for r in scenario_records)
    micro_p = (sum_tp / (sum_tp + sum_fp)) if (sum_tp + sum_fp) else 0.0
    micro_r = (sum_tp / (sum_tp + sum_fn)) if (sum_tp + sum_fn) else 0.0
    micro_f1 = (2 * micro_p * micro_r / (micro_p + micro_r)) if (micro_p + micro_r) else 0.0
    macro_p = sum(r["routing"]["precision"] for r in scenario_records) / total if total else 0.0
    macro_r = sum(r["routing"]["recall"] for r in scenario_records) / total if total else 0.0

    # F. Unnecessary Agent Invocation Rate
    total_invoked_calls = sum(r["routing"]["total_calls"] for r in scenario_records)
    total_unnecessary_calls = sum(r["routing"]["unnecessary_calls"] for r in scenario_records)
    unnecessary_rate = (
        round((total_unnecessary_calls / total_invoked_calls) * 100.0, 2)
        if total_invoked_calls
        else 0.0
    )

    # B. Constraint Extraction Accuracy (overall + per-field)
    total_c_fields = sum(r["constraints"]["total_fields"] for r in scenario_records)
    matched_c_fields = sum(r["constraints"]["matched_fields"] for r in scenario_records)
    per_field_stats: dict[str, dict[str, int]] = {}
    for r in scenario_records:
        for field, info in r["constraints"]["details"].items():
            st = per_field_stats.setdefault(field, {"matched": 0, "total": 0, "unsupported": 0})
            st["total"] += 1
            if info["matched"]:
                st["matched"] += 1
            if not info["schema_supported"]:
                st["unsupported"] += 1
    per_field_accuracy = {
        field: {
            "accuracy_pct": round((st["matched"] / st["total"]) * 100.0, 2),
            "matched": st["matched"],
            "total": st["total"],
            "schema_missing_count": st["unsupported"],
        }
        for field, st in sorted(per_field_stats.items())
    }

    # C. Tool Execution Success Rate (separating healthy vs intentional fault injection)
    all_tools: list[dict[str, Any]] = []
    healthy_tools: list[dict[str, Any]] = []
    fault_injected_tools: list[dict[str, Any]] = []
    for r in scenario_records:
        is_fault_scenario = r["category"] == "mcp_tool_failure"
        for t in r["trace"]["tool_executions"]:
            all_tools.append(t)
            if is_fault_scenario:
                fault_injected_tools.append(t)
            else:
                healthy_tools.append(t)

    def _tool_stats(items: list[dict[str, Any]]) -> dict[str, Any]:
        cnt = len(items)
        ok = sum(1 for t in items if t["status"] == "success")
        fail = cnt - ok
        avg_lat = round(sum(t["latency_ms"] for t in items) / cnt, 3) if cnt else 0.0
        return {
            "total_calls": cnt,
            "successful_calls": ok,
            "failed_calls": fail,
            "success_rate_pct": round((ok / cnt) * 100.0, 2) if cnt else None,
            "avg_latency_ms": avg_lat,
        }

    # D. Itinerary Completeness
    completeness_scores = [
        r["completeness"]["score_pct"]
        for r in scenario_records
        if r["completeness"]["score_pct"] is not None
    ]
    avg_completeness = (
        round(sum(completeness_scores) / len(completeness_scores), 2)
        if completeness_scores
        else None
    )

    # E. Revision Success Rate
    rev_records = [r for r in scenario_records if r.get("revision") is not None]
    rev_success = sum(1 for r in rev_records if r["revision"]["success"])
    rev_rate = round((rev_success / len(rev_records)) * 100.0, 2) if rev_records else None

    # Latency
    avg_exec_ms = (
        round(sum(r["trace"]["total_execution_time_ms"] for r in scenario_records) / total, 3)
        if total
        else 0.0
    )

    # Category summary
    categories: dict[str, dict[str, int]] = {}
    for r in scenario_records:
        cat = categories.setdefault(r["category"], {"total": 0, "passed": 0, "failed": 0})
        cat["total"] += 1
        if r["passed"]:
            cat["passed"] += 1
        else:
            cat["failed"] += 1

    return {
        "execution_mode": "simulated",
        "scenarios_summary": {
            "total": total,
            "passed": passed,
            "failed": failed,
            "pass_rate_pct": round((passed / total) * 100.0, 2) if total else 0.0,
            "by_category": categories,
        },
        "A_agent_routing": {
            "routing_accuracy_pct": round((routing_exact / total) * 100.0, 2) if total else 0.0,
            "exact_matches": routing_exact,
            "guardrail_accuracy_pct": round((guardrail_ok / total) * 100.0, 2) if total else 0.0,
            "micro_precision": round(micro_p, 4),
            "micro_recall": round(micro_r, 4),
            "micro_f1": round(micro_f1, 4),
            "macro_precision": round(macro_p, 4),
            "macro_recall": round(macro_r, 4),
        },
        "B_constraint_extraction": {
            "overall_accuracy_pct": round((matched_c_fields / total_c_fields) * 100.0, 2)
            if total_c_fields
            else None,
            "matched_fields": matched_c_fields,
            "total_expected_fields": total_c_fields,
            "per_field": per_field_accuracy,
        },
        "C_tool_execution": {
            "execution_mode": "simulated",
            "overall": _tool_stats(all_tools),
            "healthy_scenarios": _tool_stats(healthy_tools),
            "fault_injection_scenarios": _tool_stats(fault_injected_tools),
        },
        "D_itinerary_completeness": {
            "average_completeness_pct": avg_completeness,
            "scenarios_evaluated": len(completeness_scores),
        },
        "E_revision_success": {
            "revision_success_rate_pct": rev_rate,
            "successful_revisions": rev_success,
            "total_revision_scenarios": len(rev_records),
        },
        "F_unnecessary_agent_invocation": {
            "unnecessary_invocation_rate_pct": unnecessary_rate,
            "unnecessary_calls": total_unnecessary_calls,
            "total_invoked_calls": total_invoked_calls,
        },
        "revision_efficiency": revision_efficiency,
        "performance": {
            "avg_execution_time_ms": avg_exec_ms,
        },
    }
