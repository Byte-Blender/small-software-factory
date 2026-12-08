"""Structured tracing: one JSON line per event, for debugging and later evals."""

from __future__ import annotations

import json
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


@dataclass
class TraceEvent:
    run_id: str
    agent: str
    turn: int
    event: str
    tool: str | None = None
    duration_ms: int | None = None
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    outcome: str | None = None
    detail: dict[str, Any] = field(default_factory=dict)
    timestamp: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )


class Tracer:
    def __init__(self, run_id: str, log_dir: str | Path = "logs"):
        self.run_id = run_id
        self.log_dir = Path(log_dir)
        self.log_dir.mkdir(parents=True, exist_ok=True)
        self.path = self.log_dir / f"{run_id}.jsonl"

    def emit(
        self,
        agent: str,
        event: str,
        *,
        turn: int = 0,
        tool: str | None = None,
        duration_ms: int | None = None,
        prompt_tokens: int | None = None,
        completion_tokens: int | None = None,
        outcome: str | None = None,
        **detail: Any,
    ) -> TraceEvent:
        record = TraceEvent(
            run_id=self.run_id,
            agent=agent,
            turn=turn,
            event=event,
            tool=tool,
            duration_ms=duration_ms,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            outcome=outcome,
            detail=detail,
        )
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(asdict(record), ensure_ascii=False) + "\n")
        return record


class Timer:
    """Context manager returning elapsed milliseconds."""

    def __init__(self):
        self.ms = 0

    def __enter__(self) -> "Timer":
        self._start = time.perf_counter()
        return self

    def __exit__(self, *exc) -> None:
        self.ms = int((time.perf_counter() - self._start) * 1000)
