"""Dependency-based revision optimization & Baseline vs Optimized comparison.

Models direct constraint dependencies and indirect agent-to-agent dependencies
aligned with WanderGraph's actual AGENT_ORDER:
  flight_agent -> hotel_agent -> weather_agent -> budget_agent -> itinerary_agent
"""

from __future__ import annotations

from dataclasses import dataclass, asdict
from typing import Any


AGENT_ORDER: list[str] = [
    "flight_agent",
    "hotel_agent",
    "weather_agent",
    "budget_agent",
    "itinerary_agent",
]

# Direct input/constraint fields that invalidate each agent's cached output.
DIRECT_FIELD_DEPS: dict[str, set[str]] = {
    "flight_agent": {"origin", "destination", "dates", "duration", "travelers"},
    "hotel_agent": {
        "destination",
        "dates",
        "duration",
        "travelers",
        "budget",
        "travel_style",
        "special_preferences",
    },
    "weather_agent": {"destination", "dates", "duration", "weather_request"},
    "budget_agent": {"budget", "currency", "duration", "travelers", "travel_style"},
    "itinerary_agent": {
        "origin",
        "destination",
        "dates",
        "duration",
        "travelers",
        "budget",
        "currency",
        "travel_style",
        "special_preferences",
        "activities",
    },
}

# Indirect upstream -> downstream agent dependencies.
# Example: when flight_agent or hotel_agent reruns (e.g., prices/dates/origin change),
# budget_agent must rerun to keep cost feasibility accurate, and itinerary_agent
# must regenerate the final day-by-day plan.
AGENT_DOWNSTREAM_DEPS: dict[str, set[str]] = {
    "flight_agent": {"budget_agent", "itinerary_agent"},
    "hotel_agent": {"budget_agent", "itinerary_agent"},
    "weather_agent": {"itinerary_agent"},
    "budget_agent": {"itinerary_agent"},
    "itinerary_agent": set(),
}

# Cached TravelState result keys invalidated when an agent reruns.
AGENT_RESULT_KEYS: dict[str, str] = {
    "flight_agent": "flight_results",
    "hotel_agent": "hotel_results",
    "weather_agent": "weather_results",
    "budget_agent": "budget_results",
    "itinerary_agent": "itinerary",
}


@dataclass
class RevisionComparison:
    scenario_id: str
    changed_fields: list[str]
    initial_agents: list[str]
    baseline_agents_rerun: list[str]
    optimized_agents_rerun: list[str]
    reused_agents: list[str]
    invalidated_state_keys: list[str]
    baseline_calls: int
    optimized_calls: int
    calls_saved: int
    calls_saved_pct: float
    correctness_verified: bool
    missing_required_agents: list[str]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def compute_affected_agents(
    changed_fields: list[str],
    active_agents: list[str],
    required_new_agents: list[str] | None = None,
) -> tuple[list[str], list[str], list[str]]:
    """Return (agents_to_rerun, reused_agents, invalidated_state_keys).

    Uses transitive closure over AGENT_DOWNSTREAM_DEPS so indirect dependencies
    are always invalidated and rerun without sacrificing correctness.
    """
    changed_set = {f.strip().lower() for f in changed_fields if f}
    active_set = {a for a in active_agents if a in AGENT_ORDER}
    new_set = {a for a in (required_new_agents or []) if a in AGENT_ORDER}

    # Include any newly needed specialist (e.g., user adds budget or weather request).
    if "budget" in changed_set or "currency" in changed_set:
        new_set.add("budget_agent")
    if "weather_request" in changed_set:
        new_set.add("weather_agent")

    scope = active_set | new_set | {"itinerary_agent"}

    # Step 1: Direct invalidation
    dirty: set[str] = set(new_set)
    for agent in scope:
        if changed_set & DIRECT_FIELD_DEPS.get(agent, set()):
            dirty.add(agent)

    # Step 2: Destination change invalidates every specialist in scope
    if "destination" in changed_set:
        dirty |= scope

    # Always regenerate itinerary on any revision
    dirty.add("itinerary_agent")

    # Step 3: Transitive propagation along indirect agent dependencies
    queue = list(dirty)
    while queue:
        current = queue.pop(0)
        for downstream in AGENT_DOWNSTREAM_DEPS.get(current, set()):
            if downstream in scope and downstream not in dirty:
                dirty.add(downstream)
                queue.append(downstream)

    to_rerun = [a for a in AGENT_ORDER if a in dirty]
    reused = [a for a in AGENT_ORDER if a in active_set and a not in dirty]
    invalidated_keys = [AGENT_RESULT_KEYS[a] for a in to_rerun]
    return to_rerun, reused, invalidated_keys


def compare_revision_strategies(scenario: dict[str, Any]) -> RevisionComparison:
    """Compare Baseline (rerun all relevant agents) vs Optimized (dependency DAG)."""
    changed_fields = list(scenario.get("changed_fields") or [])
    initial_agents = list(
        scenario.get("expected_initial_agents") or scenario.get("expected_agents") or []
    )
    all_relevant = list(scenario.get("expected_agents") or initial_agents)

    # Baseline strategy: rerun EVERY relevant agent on every revision.
    baseline_agents = [a for a in AGENT_ORDER if a in set(all_relevant)]

    # Optimized strategy: rerun ONLY affected agents (direct + indirect deps).
    newly_added = [a for a in all_relevant if a not in initial_agents]
    optimized_agents, reused_agents, invalidated_keys = compute_affected_agents(
        changed_fields=changed_fields,
        active_agents=initial_agents,
        required_new_agents=newly_added,
    )

    # Verify correctness against scenario ground truth when specified.
    expected_opt = set(scenario.get("expected_revision_agents_optimized") or optimized_agents)
    missing_required = sorted(expected_opt - set(optimized_agents))

    baseline_calls = len(baseline_agents)
    optimized_calls = len(optimized_agents)
    calls_saved = baseline_calls - optimized_calls
    saved_pct = (
        round((calls_saved / baseline_calls) * 100.0, 2) if baseline_calls > 0 else 0.0
    )

    return RevisionComparison(
        scenario_id=str(scenario["id"]),
        changed_fields=changed_fields,
        initial_agents=initial_agents,
        baseline_agents_rerun=baseline_agents,
        optimized_agents_rerun=optimized_agents,
        reused_agents=reused_agents,
        invalidated_state_keys=invalidated_keys,
        baseline_calls=baseline_calls,
        optimized_calls=optimized_calls,
        calls_saved=calls_saved,
        calls_saved_pct=saved_pct,
        correctness_verified=len(missing_required) == 0,
        missing_required_agents=missing_required,
    )


def aggregate_revision_efficiency(
    comparisons: list[RevisionComparison],
) -> dict[str, Any]:
    """Compute overall baseline vs optimized agent calls saved (%)."""
    total_baseline = sum(c.baseline_calls for c in comparisons)
    total_optimized = sum(c.optimized_calls for c in comparisons)
    total_saved = total_baseline - total_optimized
    saved_pct = (
        round((total_saved / total_baseline) * 100.0, 2) if total_baseline > 0 else 0.0
    )
    all_correct = all(c.correctness_verified for c in comparisons) if comparisons else True

    return {
        "scenarios_compared": len(comparisons),
        "baseline_total_agent_calls": total_baseline,
        "optimized_total_agent_calls": total_optimized,
        "total_calls_saved": total_saved,
        "agent_calls_saved_pct": saved_pct,
        "correctness_preserved_all": all_correct,
        "per_scenario": [c.to_dict() for c in comparisons],
    }
