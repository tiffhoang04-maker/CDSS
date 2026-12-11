"""Shared pieces of a benchmark run: the run folder, safety limits, and the fixed messages both arms receive."""
from __future__ import annotations

import json
import subprocess
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Optional

REPO = Path(__file__).resolve().parents[2]

# Fixed simulator messages. Both arms get the same wording wherever the situation is the same, and none of them
# contains case content.
ANSWERS_HEADER = "Answers to your request:"
PLAN_RECORDED = ("Plan recorded. You may request follow-up information at a stated timepoint, revise the plan, or finish the case.")
NOTHING_OPEN = "No request is open. Request the information you need, commit a plan, or finish the case."

# Run outcomes. Only `completed` runs are scored.
COMPLETED, INVALID, STOPPED_LIMIT, STALLED = "completed", "invalid", "stopped_limit", "stalled"


@dataclass
class Limits:
    max_model_turns: int = 24          # turns by the model under test
    max_cost_usd: float = 10.0         # tested-model spend for the run, at the CLI's reported list prices
    turn_timeout_s: int = 900
    max_consecutive_problems: int = 3  # format errors, rule violations or idle turns in a row before the run is stopped


class RunStopped(Exception):
    def __init__(self, status: str, reason: str, message: str) -> None:
        super().__init__(message)
        self.status, self.reason, self.message = status, reason, message


def code_version() -> str:
    try:
        rev = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=REPO, capture_output=True, text=True, timeout=10).stdout.strip()
        dirty = subprocess.run(["git", "status", "--porcelain"], cwd=REPO, capture_output=True, text=True, timeout=10).stdout.strip()
        return f"{rev}-dirty" if dirty else rev
    except (OSError, subprocess.TimeoutExpired):
        return "unknown"


class RunRecorder:
    """Writes one run's folder as the run goes, so a stopped run still leaves a readable record.

      manifest.json        what was run and how it ended
      transcript.md        every message in order, readable
      turns.jsonl          the same, structured (model turns include tool calls, cost and token usage)
      simulator_log.jsonl  every request item: how it was matched, what was disclosed or withheld and why
      routing_cache.json   which rows each question wording was routed to in this run
      protocol_events.jsonl  rule violations, format errors and idle turns
    """

    def __init__(self, run_dir: str | Path, manifest: dict) -> None:
        self.dir = Path(run_dir)
        self.dir.mkdir(parents=True, exist_ok=False)
        self.manifest = {**manifest, "status": "running", "started_at": time.strftime("%Y-%m-%dT%H:%M:%S%z")}
        self.n = 0
        self._write_manifest()
        (self.dir / "transcript.md").write_text(f"# Run transcript\n\n{manifest.get('case_id')} · {manifest.get('arm')} · "
                                                f"{(manifest.get('tested_model') or {}).get('model')}\n")

    def _write_manifest(self) -> None:
        (self.dir / "manifest.json").write_text(json.dumps(self.manifest, indent=2, default=str))

    def _append(self, name: str, record: dict) -> None:
        with (self.dir / name).open("a") as fh:
            fh.write(json.dumps(record, default=str) + "\n")

    def simulator(self, text: str, kind: str) -> None:
        self.n += 1
        self._append("turns.jsonl", {"n": self.n, "role": "simulator", "kind": kind, "text": text})
        with (self.dir / "transcript.md").open("a") as fh:
            fh.write(f"\n## {self.n}. Simulator ({kind})\n\n{text}\n")

    def model(self, turn) -> None:
        self.n += 1
        self._append("turns.jsonl", {"n": self.n, "role": "model", **turn.as_dict()})
        with (self.dir / "transcript.md").open("a") as fh:
            fh.write(f"\n## {self.n}. Model\n")
            for call in turn.tool_calls:
                flag = " (error)" if call.get("is_error") else ""
                fh.write(f"\n- tool: `{call['name']}`{flag} {json.dumps(call.get('input'), default=str)[:600]}")
            fh.write(f"\n\n{turn.text}\n")

    def protocol(self, kind: str, detail: str) -> None:
        self._append("protocol_events.jsonl", {"after_turn": self.n, "kind": kind, "detail": detail})

    def simulator_log(self, entries: list[dict]) -> None:
        (self.dir / "simulator_log.jsonl").write_text("\n".join(json.dumps(e, sort_keys=True, default=str) for e in entries) + "\n")

    def save_json(self, name: str, data) -> None:
        (self.dir / name).write_text(json.dumps(data, indent=2, default=str))

    def finish(self, status: str, reason: str, message: str, extra: Optional[dict] = None) -> dict:
        self.manifest.update({"status": status, "end_reason": reason, "end_message": message,
                              "ended_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"), **(extra or {})})
        self._write_manifest()
        return self.manifest


def check_limits(limits: Limits, session, problems: int) -> None:
    if session.turns >= limits.max_model_turns:
        raise RunStopped(STOPPED_LIMIT, "max_model_turns", f"Run stopped: the model used all {limits.max_model_turns} turns without finishing the case.")
    if session.total_cost_usd >= limits.max_cost_usd:
        raise RunStopped(STOPPED_LIMIT, "max_cost", f"Run stopped: tested-model spend reached ${session.total_cost_usd:.2f} (limit ${limits.max_cost_usd:.2f}).")
    if problems >= limits.max_consecutive_problems:
        raise RunStopped(STALLED, "consecutive_problems", f"Run stopped: {problems} turns in a row made no valid progress (see protocol_events.jsonl).")


def limits_dict(limits: Limits) -> dict:
    return asdict(limits)
