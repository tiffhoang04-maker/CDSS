"""KG arm: the model under test works through the CDSS MCP server. The server records every information request and
committed plan; after each model turn this loop reads that record, answers the open request items through the same
disclosure code as the LLM-only arm, and sends the answers back as the next message.
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Callable, Optional

from .disclosure import DisclosureSession, PlanState, RequestItem, RunInvalid
from .runlib import (ANSWERS_HEADER, COMPLETED, INVALID, NOTHING_OPEN, PLAN_RECORDED, REPO, Limits, RunRecorder, RunStopped,
                     check_limits)
from .session import TestedModelError

MCP_TEMPLATE = REPO / "scripts/cdss_mcp_claude.json"
EXPORT_SCRIPT = REPO / "scripts/export_run_state.py"
SERVER_NAME = "cdss-kg"
TOOL_PREFIX = f"mcp__{SERVER_NAME}__"
ARM_NOTE = ("\n\nThis is an interactive case: open the encounter with mode interactive_simulation. After the opening "
            "presentation you are told only what you request with information_request (rule 18). Use only the cdss-kg "
            "tools and the facts given in this conversation. Treat this as a new patient.")
STILL_OPEN = ("These requested items are still open on the server. Record each answer as rule 18b describes before "
              "continuing. The answers were:")


def write_mcp_config(run_dir: Path, template: Path = MCP_TEMPLATE) -> tuple[Path, Path, dict]:
    """A per-run copy of the server launch config with its own empty database, so runs never share state."""
    config = json.loads(template.read_text())
    server = config["mcpServers"][SERVER_NAME]
    store = run_dir / "server_store.sqlite3"
    server["env"]["CDSS_STORE_PATH"] = str(store)
    path = run_dir / "mcp_config.json"
    path.write_text(json.dumps(config, indent=2))
    return path, store, server


def host_instructions(server: dict) -> str:
    """The server's host instructions, read in a separate process so this package never imports the server."""
    out = subprocess.run([server["command"], "-c", "from cdss.server.app import HOST_INSTRUCTIONS; print(HOST_INSTRUCTIONS)"],
                         env={**server["env"]}, capture_output=True, text=True, timeout=60)
    if out.returncode != 0 or not out.stdout.strip():
        raise RuntimeError(f"could not read the server host instructions: {out.stderr[-400:]}")
    return out.stdout.strip() + ARM_NOTE


def make_exporter(server: dict, store: Path) -> Callable[[bool], dict]:
    def export(bundle: bool = False) -> dict:
        argv = [server["command"], str(EXPORT_SCRIPT), str(store)] + (["--bundle"] if bundle else [])
        out = subprocess.run(argv, env={**server["env"]}, capture_output=True, text=True, timeout=120)
        if out.returncode != 0:
            raise RuntimeError(f"could not read the run's server state: {out.stderr[-400:]}")
        return json.loads(out.stdout)
    return export


def run_kg(bank, session, disclosure: DisclosureSession, rec: RunRecorder, limits: Limits, export: Callable[[bool], dict]) -> dict:
    answered: dict[tuple[str, str], str] = {}     # (request event, item ref) -> the reply line already sent
    problems, plans_seen = 0, 0
    message, kind = bank.opening_presentation, "opening_presentation"
    state: dict = {}

    def finish(status: str, reason: str, text: str) -> dict:
        rec.simulator_log(disclosure.log)
        try:
            rec.save_json("server_export.json", export(True))
        except Exception as exc:                  # the run record is still useful without the server export
            rec.protocol("server_export_failed", str(exc))
        return rec.finish(status, reason, text, {"model_turns": session.turns, "tested_model_cost_usd": round(session.total_cost_usd, 4),
                                                  "plans_committed": state.get("plan_count", 0), "request_turns": state.get("request_count", 0),
                                                  "encounter_count": state.get("encounter_count"), "startup": session.startup})

    try:
        while True:
            check_limits(limits, session, problems)
            rec.simulator(message, kind)
            turn = session.send(message)
            rec.model(turn)
            state = export(False)
            if state.get("finalized") or state.get("closed"):
                return finish(COMPLETED, "case_finalized" if state.get("finalized") else "encounter_closed",
                              "The model finalised the case on the server.")
            has_plan = bool(state.get("has_plan"))
            classes = tuple((state.get("active_plan") or {}).get("treatment_classes") or ())
            open_items = state.get("open_items") or []
            new = [i for i in open_items if (i["request_event_id"], i["ref"]) not in answered]
            if new:
                lines = []
                for request_id in dict.fromkeys(i["request_event_id"] for i in new):       # one request at a time, in order
                    group = [i for i in new if i["request_event_id"] == request_id]
                    items = [RequestItem(ref=i["ref"], kind=i["kind"], text=i.get("text") or "", stage=i.get("stage")) for i in group]
                    results = disclosure.respond(items, PlanState(has_plan, classes), group[0].get("timepoint"), request_id=request_id)
                    for i, line in zip(group, DisclosureSession.render(results).splitlines()):
                        answered[(request_id, i["ref"])] = line
                        lines.append(line)
                rec.simulator_log(disclosure.log)
                problems = 0
                message, kind = ANSWERS_HEADER + "\n" + "\n".join(lines), "answers"
            elif open_items:
                problems += 1
                rec.protocol("answers_not_recorded", f"{len(open_items)} answered item(s) still open on the server")
                repeat = "\n".join(answered[(i["request_event_id"], i["ref"])] for i in open_items)
                message, kind = STILL_OPEN + "\n" + repeat, "answers_repeated"
            elif state.get("plan_count", 0) > plans_seen:
                plans_seen = state["plan_count"]
                problems = 0
                message, kind = PLAN_RECORDED, "plan_recorded"
            else:
                problems += 1
                rec.protocol("idle_turn", "the turn ended with no open request, no new plan and no finalisation")
                message, kind = NOTHING_OPEN, "nothing_open"
    except RunStopped as stop:
        return finish(stop.status, stop.reason, stop.message)
    except RunInvalid as exc:
        return finish(INVALID, (disclosure.invalid or {}).get("reason", "matcher_failed"), str(exc))
    except TestedModelError as exc:
        return finish(INVALID, exc.reason, f"Run stopped and marked invalid. The model under test could not complete a turn: "
                                           f"{exc.reason.replace('_', ' ')} (it said: {exc.detail}). Discard this run and start it again.")
