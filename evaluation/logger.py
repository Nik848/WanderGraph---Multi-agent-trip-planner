"""Lightweight structured execution logger for WanderGraph evaluations.

Redacts credentials, API keys, database URLs, and sensitive tokens before saving.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field, asdict
from typing import Any


_SECRET_PATTERNS = [
    (re.compile(r"postgres(?:ql)?://[^\s\"']+", re.IGNORECASE), "postgresql://[REDACTED]"),
    (re.compile(r"(tavilyApiKey=)[^&\s\"']+", re.IGNORECASE), r"\1[REDACTED]"),
    (re.compile(r"(access_key=)[^&\s\"']+", re.IGNORECASE), r"\1[REDACTED]"),
    (re.compile(r"(appid=)[^&\s\"']+", re.IGNORECASE), r"\1[REDACTED]"),
    (re.compile(r"\b(gsk_|tvly-|lsv2_)[A-Za-z0-9_\-]{8,}\b"), r"\1[REDACTED]"),
    (re.compile(r"(Bearer\s+)[A-Za-z0-9\._\-]{8,}", re.IGNORECASE), r"\1[REDACTED]"),
    (re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"), "[EMAIL_REDACTED]"),
]


def redact_secrets(value: Any) -> Any:
    """Recursively scrub credentials and sensitive strings from logs."""
    if isinstance(value, str):
        cleaned = value
        for pattern, replacement in _SECRET_PATTERNS:
            cleaned = pattern.sub(replacement, cleaned)
        return cleaned
    if isinstance(value, list):
        return [redact_secrets(item) for item in value]
    if isinstance(value, dict):
        return {str(k): redact_secrets(v) for k, v in value.items()}
    return value


@dataclass
class ToolCallRecord:
    tool_name: str
    agent_name: str
    status: str  # "success" | "failed"
    latency_ms: float
    execution_mode: str = "simulated"  # "simulated" | "live"
    error: str = ""

    def to_dict(self) -> dict[str, Any]:
        return redact_secrets(asdict(self))


@dataclass
class ScenarioTrace:
    scenario_id: str
    category: str
    execution_mode: str = "simulated"  # "simulated" | "live"
    guardrail_allowed: bool = True
    selected_agents: list[str] = field(default_factory=list)
    invoked_agents: list[str] = field(default_factory=list)
    agent_timings_ms: dict[str, float] = field(default_factory=dict)
    extracted_constraints: dict[str, Any] = field(default_factory=dict)
    tool_executions: list[ToolCallRecord] = field(default_factory=list)
    total_execution_time_ms: float = 0.0
    final_output: str = ""
    revision_info: dict[str, Any] = field(default_factory=dict)
    agent_invocation_count: int = 0
    error: str = ""

    def record_agent(self, agent_name: str, duration_ms: float) -> None:
        self.invoked_agents.append(agent_name)
        self.agent_timings_ms[agent_name] = round(
            self.agent_timings_ms.get(agent_name, 0.0) + duration_ms, 3
        )
        self.agent_invocation_count = len(self.invoked_agents)

    def record_tool(
        self,
        tool_name: str,
        agent_name: str,
        status: str,
        latency_ms: float,
        execution_mode: str = "simulated",
        error: str = "",
    ) -> None:
        self.tool_executions.append(
            ToolCallRecord(
                tool_name=tool_name,
                agent_name=agent_name,
                status=status,
                latency_ms=round(latency_ms, 3),
                execution_mode=execution_mode,
                error=redact_secrets(str(error))[:400] if error else "",
            )
        )

    def to_dict(self) -> dict[str, Any]:
        return redact_secrets(
            {
                "scenario_id": self.scenario_id,
                "category": self.category,
                "execution_mode": self.execution_mode,
                "guardrail_allowed": self.guardrail_allowed,
                "selected_agents": list(self.selected_agents),
                "invoked_agents": list(self.invoked_agents),
                "agent_timings_ms": dict(self.agent_timings_ms),
                "extracted_constraints": dict(self.extracted_constraints),
                "tool_executions": [t.to_dict() for t in self.tool_executions],
                "total_execution_time_ms": round(self.total_execution_time_ms, 3),
                "final_output_preview": str(self.final_output)[:600],
                "revision_info": dict(self.revision_info),
                "agent_invocation_count": self.agent_invocation_count,
                "error": self.error,
            }
        )


class Timer:
    """Simple wall-clock timer returning elapsed milliseconds."""

    def __enter__(self) -> "Timer":
        self._start = time.perf_counter()
        self.elapsed_ms = 0.0
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.elapsed_ms = round((time.perf_counter() - self._start) * 1000.0, 3)
