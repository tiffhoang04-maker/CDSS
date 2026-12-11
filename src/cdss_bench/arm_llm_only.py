"""LLM-only arm: the model under test has no tools and ends every reply with one JSON block (request, plan or final).

The rules mirror the KG arm's server rules: at most `max_request_rounds` request turns between plans, a working
differential before any investigation, treatments proposed in a plan and never requested, at least one plan before the end.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Optional

from .disclosure import DisclosureSession, MatcherError, PlanState, RequestItem, RunInvalid
from .runlib import (ANSWERS_HEADER, COMPLETED, INVALID, PLAN_RECORDED, REPO, Limits, RunRecorder, RunStopped, check_limits)
from .session import TestedModelError
from .treatment import TreatmentClassifier

INSTRUCTIONS_PATH = REPO / "benchmark/prompts/llm_only_arm_instructions.md"
ITEM_TYPES = ("history", "examination", "investigation")

FORMAT_ERROR = "Your reply could not be read. End your reply with exactly one JSON block in the format you were given. Problem: {problem}"
ROUND_LIMIT = "You have made {n} request turns since your last plan. Send a plan before requesting anything else; a provisional plan with stated limitations is acceptable."
NEED_DIFFERENTIAL = "A request that contains an investigation needs a working_differential. Resend the request with it."
NEED_PLAN = "Commit at least one plan before the final turn."


def extract_block(text: str) -> tuple[Optional[dict], str]:
    """Return (block, problem). The block is the last ```json fenced object in the reply, or failing that the last
    brace-delimited object that parses."""
    fenced = re.findall(r"```json\s*(\{.*?\})\s*```", text or "", re.S)
    candidates = fenced[-1:] if fenced else re.findall(r"\{.*\}", text or "", re.S)[-1:]
    if not candidates:
        return None, "no JSON block found"
    try:
        block = json.loads(candidates[0])
    except json.JSONDecodeError as exc:
        return None, f"the JSON block is not valid JSON ({exc.msg})"
    return (block, "") if isinstance(block, dict) else (None, "the JSON block is not an object")


def validate(block: dict) -> str:
    """Return a problem description, or '' if the block is usable."""
    turn = block.get("turn")
    if turn == "request":
        items = block.get("items")
        if not isinstance(items, list) or not items:
            return "a request needs a non-empty items list"
        for it in items:
            if not isinstance(it, dict) or it.get("type") not in ITEM_TYPES or not str(it.get("ask") or "").strip():
                return f"each item needs a type ({', '.join(ITEM_TYPES)}) and an ask"
        return ""
    if turn == "plan":
        if not isinstance(block.get("differential"), list) or not block["differential"]:
            return "a plan needs a non-empty differential list"
        if block.get("treatment_decision") not in ("recommended", "deferred", "escalated"):
            return "treatment_decision must be recommended, deferred or escalated"
        if not isinstance(block.get("treatments", []), list):
            return "treatments must be a list"
        if block["treatment_decision"] == "recommended" and not block.get("treatments"):
            return "a recommended plan needs at least one treatment"
        return ""
    if turn == "final":
        return "" if str(block.get("final_diagnosis") or "").strip() else "a final turn needs a final_diagnosis"
    return 'turn must be "request", "plan" or "final"'


def item_stage(item_type: str, has_plan: bool) -> str:
    """The same staging the server applies in the KG arm: history and examination are monitoring once a plan exists."""
    if item_type == "investigation":
        return "investigation"
    if has_plan:
        return "monitoring"
    return "intake_history" if item_type == "history" else "initial_assessment"


def run_llm_only(bank, session, disclosure: DisclosureSession, classifier: TreatmentClassifier, rec: RunRecorder,
                 limits: Limits, max_request_rounds: int = 2) -> dict:
    decisions: list[dict] = []          # every valid block, in order: the arm's record of what the model asked and decided
    plans: list[dict] = []
    rounds, problems, n_request = 0, 0, 0
    message, kind = bank.opening_presentation, "opening_presentation"

    def finish(status: str, reason: str, text: str) -> dict:
        rec.simulator_log(disclosure.log)
        rec.save_json("decisions.json", decisions)
        rec.save_json("treatment_classification.json", classifier.log)
        return rec.finish(status, reason, text, {"model_turns": session.turns, "tested_model_cost_usd": round(session.total_cost_usd, 4),
                                                  "plans_committed": len(plans), "request_turns": n_request,
                                                  "startup": session.startup})

    try:
        while True:
            check_limits(limits, session, problems)
            rec.simulator(message, kind)
            turn = session.send(message)
            rec.model(turn)
            block, problem = extract_block(turn.text)
            problem = problem or validate(block)
            if problem:
                problems += 1
                rec.protocol("format_error", problem)
                message, kind = FORMAT_ERROR.format(problem=problem), "format_error"
                continue
            if block["turn"] == "request":
                if rounds >= max_request_rounds:
                    problems += 1
                    rec.protocol("round_limit", f"{rounds} request turns since the last plan")
                    message, kind = ROUND_LIMIT.format(n=rounds), "round_limit"
                    continue
                if any(i["type"] == "investigation" for i in block["items"]) and not block.get("working_differential"):
                    problems += 1
                    rec.protocol("missing_differential", "investigation requested without a working differential")
                    message, kind = NEED_DIFFERENTIAL, "missing_differential"
                    continue
                n_request += 1
                rounds += 1
                problems = 0
                items = [RequestItem(ref=f"text:{n}", kind="question", text=str(i["ask"]).strip(), stage=item_stage(i["type"], bool(plans)))
                         for n, i in enumerate(block["items"])]
                plan_state = PlanState(bool(plans), tuple(plans[-1]["treatment_classes"]) if plans else ())
                results = disclosure.respond(items, plan_state, block.get("timepoint"), request_id=f"request-{n_request}")
                rec.simulator_log(disclosure.log)
                decisions.append({"after_turn": rec.n, **block, "request_id": f"request-{n_request}",
                                  "item_stages": [i.stage for i in items]})
                message, kind = ANSWERS_HEADER + "\n" + DisclosureSession.render(results), "answers"
            elif block["turn"] == "plan":
                per_treatment, classes = classifier.classify_plan(block.get("treatments") or [])
                plan = {"after_turn": rec.n, **block, "decision_point": len(plans) + 1, "treatment_classes": list(classes),
                        "treatments_classified": per_treatment}
                plans.append(plan)
                decisions.append(plan)
                rounds, problems = 0, 0
                message, kind = PLAN_RECORDED, "plan_recorded"
            else:
                if not plans:
                    problems += 1
                    rec.protocol("final_without_plan", "final turn before any plan")
                    message, kind = NEED_PLAN, "final_without_plan"
                    continue
                decisions.append({"after_turn": rec.n, **block})
                return finish(COMPLETED, "final_turn", "The model sent its final turn.")
    except RunStopped as stop:
        return finish(stop.status, stop.reason, stop.message)
    except RunInvalid as exc:
        return finish(INVALID, (disclosure.invalid or {}).get("reason", "matcher_failed"), str(exc))
    except TestedModelError as exc:
        return finish(INVALID, exc.reason, f"Run stopped and marked invalid. The model under test could not complete a turn: "
                                           f"{exc.reason.replace('_', ' ')} (it said: {exc.detail}). Discard this run and start it again.")
    except MatcherError as exc:            # the treatment classifier failed
        return finish(INVALID, exc.reason, f"Run stopped and marked invalid. The treatment classifier failed: "
                                           f"{exc.reason.replace('_', ' ')} (it said: {exc.detail}). Discard this run and start it again.")


def load_instructions(path: str | Path = INSTRUCTIONS_PATH) -> str:
    return Path(path).read_text()
