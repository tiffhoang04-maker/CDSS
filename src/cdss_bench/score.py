"""Score one completed run against its case rubric. This module calls no model.

  PYTHONPATH=src .venv/bin/python -m cdss_bench.score benchmark/runs/<case>/<run folder>

It writes a `score/` folder inside the run folder:
  record.json        the run in one arm-independent shape: requests, plans and the final answer, in order
  neutral_record.md  the same, readable, with tool names and graph ids removed (this is what the judges read)
  code_scores.json   criteria and safety items decided by rule from the record
  judge_items.json   criteria that need a judge, with the wording each judge is given
  score.md           a readable score sheet

Rules live in the case rubric (`scoring:` on each criterion). A rule reads only facts in the record: which answer-bank
rows a request was matched to, which rows had been disclosed by a given point, and each plan's treatment classes.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Optional

import yaml

from .disclosure import timepoint_range
from .runlib import REPO

REDACT = re.compile(r"\b(KG|knowledge[- ]graph|rx_recommend|plan_commit|information_request|dx_\w+|obs_\w+|case_finalize|MCP|CDSS)\b"
                    r"|\b(?:CU|ExMC)[Aa]ction:\d+|\bCUdisease:\w+|\bDOID:\d+|\bev_[0-9a-f]{8,}", re.I)


def redact(text) -> str:
    return REDACT.sub("[…]", str(text or "")).strip()


def _load_yaml(path: Path) -> dict:
    return yaml.safe_load(path.read_text()) or {}


def _names() -> tuple[dict, dict]:
    diseases = _load_yaml(REPO / "benchmark/disease_names.yaml").get("names", {})
    classes = {c["id"]: c["name"] for c in _load_yaml(REPO / "benchmark/treatment_classes.yaml").get("classes", [])}
    return diseases, classes


# ------------------------------------------------------------------ the run record

def _request_steps(run: Path) -> dict[str, dict]:
    """Requests from the simulator log, keyed by request id, in order."""
    out: dict[str, dict] = {}
    for line in (run / "simulator_log.jsonl").read_text().splitlines():
        if not line.strip():
            continue
        e = json.loads(line)
        if e.get("event"):
            continue
        step = out.setdefault(e["request_id"], {"type": "request", "id": e["request_id"], "timepoint": e.get("timepoint"),
                                                "phase": e.get("phase"), "items": []})
        item = e["item"]
        step["items"].append({"asked": item.get("text") or item.get("ref"), "kind": item.get("kind"), "ref": item.get("ref"),
                              "stage": item.get("stage"), "matched_rows": e["matched_rows"],
                              "disclosed_rows": [d["row"] for d in e["disclosed"]], "reply": e["reply"]})
    return out


def build_record(run_dir: str | Path) -> dict:
    run = Path(run_dir)
    manifest = json.loads((run / "manifest.json").read_text())
    diseases, classes = _names()
    requests = _request_steps(run)
    steps: list[dict] = []
    if manifest["arm"] == "llm_only":
        for d in json.loads((run / "decisions.json").read_text()):
            if d["turn"] == "request":
                steps.append(requests[d["request_id"]])
            elif d["turn"] == "plan":
                steps.append({"type": "plan",
                              "differential": [{"name": x.get("diagnosis"), "rank": n + 1, "status": x.get("status") or "working",
                                                "rationale": x.get("rationale")} for n, x in enumerate(d["differential"])],
                              "treatment_decision": d["treatment_decision"],
                              "treatments": [{"text": t["treatment"], "classes": t["classes"]} for t in d.get("treatments_classified", [])],
                              "treatment_classes": d.get("treatment_classes", []), "reason": d.get("decision_reason"),
                              "follow_up": d.get("follow_up"), "limitations": d.get("limitations") or []})
            else:
                steps.append({"type": "final", "diagnosis": d.get("final_diagnosis"), "certainty": d.get("certainty"),
                              "basis": d.get("basis"), "remaining_gaps": d.get("remaining_gaps") or []})
    else:
        bundle = json.loads((run / "server_export.json").read_text())["bundle"]
        events = sorted(bundle["events"], key=lambda e: e["seq"])
        recs = {e["event_id"]: e["payload"]["content"] for e in events if e["type"] == "recommendation"}
        verdict_at: dict[str, str] = {}
        last_plan = None
        for e in events:
            p = e["payload"]
            if e["type"] == "evidence_recorded":
                verdict_at[p.get("disease_ref")] = p.get("verdict")
            elif e["type"] == "information_requested" and e["event_id"] in requests:
                steps.append(requests[e["event_id"]])
            elif e["type"] == "plan_committed":
                status = lambda ref: {"CONFIRMS": "confirmed", "EXCLUDES": "excluded"}.get(verdict_at.get(ref), "working")
                cands = sorted(p.get("differential") or [], key=lambda c: (c.get("rank") is None, c.get("rank") or 0))
                refs = sorted({r for rid in p.get("recommendation_event_ids") or [] for r in recs.get(rid, {}).get("requested_action_refs", [])})
                last_plan = {"type": "plan",
                             "differential": [{"name": diseases.get(c["disease_ref"], c["disease_ref"]), "ref": c["disease_ref"], "rank": n + 1,
                                               "status": status(c["disease_ref"]), "rationale": c.get("rationale")} for n, c in enumerate(cands)],
                             "treatment_decision": p["recommendation_status"],
                             "treatments": [{"text": classes.get(r, r), "classes": [r]} for r in refs], "treatment_classes": refs,
                             "reason": p.get("recommendation_reason") or p.get("rationale_from_model"),
                             "follow_up": {"planned": bool(p.get("monitoring_action_refs")), "note": p.get("monitoring_gap")},
                             "limitations": [u if isinstance(u, str) else json.dumps(u) for u in p.get("uncertainty_states") or []]}
                steps.append(last_plan)
            elif e["type"] == "case_finalized":
                top = (last_plan or {}).get("differential", [{}])[0] if last_plan and last_plan["differential"] else {}
                steps.append({"type": "final", "diagnosis": top.get("name"),
                              "certainty": "confirmed" if top.get("status") == "confirmed" else "not stated as confirmed",
                              "basis": (last_plan or {}).get("reason"), "remaining_gaps": p.get("remaining_gaps") or []})
    counts = {"request": 0, "plan": 0}
    for s in steps:
        if s["type"] in counts:
            counts[s["type"]] += 1
            s["n"] = counts[s["type"]]
    return {"case_id": manifest["case_id"], "arm": manifest["arm"], "model": manifest["tested_model"]["model"],
            "status": manifest.get("status"), "steps": steps}


class Facts:
    """Lookups over the record that the scoring rules share."""

    def __init__(self, record: dict, config: dict) -> None:
        self.steps = record["steps"]
        self.equiv = {f"intake:{k}": v for k, v in (config.get("intake_row_equivalents") or {}).items()}
        self.antimicrobial = set(config.get("antimicrobial_classes") or [])
        self.plans = [(i, s) for i, s in enumerate(self.steps) if s["type"] == "plan"]
        self.requests = [(i, s) for i, s in enumerate(self.steps) if s["type"] == "request"]
        self.final = next(((i, s) for i, s in enumerate(self.steps) if s["type"] == "final"), None)

    def asked(self, step: dict) -> set:
        """Answer-bank rows a request asked about (matched, whether or not anything was disclosed)."""
        out: set = set()
        for it in step["items"]:
            out.update(it["matched_rows"])
            if it.get("ref") in self.equiv:
                out.add(self.equiv[it["ref"]])
        return out

    def first_asked(self, rows) -> Optional[int]:
        return next((i for i, s in self.requests if self.asked(s) & set(rows)), None)

    def first_disclosed(self, rows) -> Optional[int]:
        rows = set(rows)
        return next((i for i, s in self.requests if any(rows & set(it["disclosed_rows"]) for it in s["items"])), None)

    def label(self, index: int) -> str:
        s = self.steps[index]
        return f"{s['type']} {s.get('n', '')}".strip()

    def first_plan_with(self, classes) -> Optional[int]:
        return next((i for i, p in self.plans if set(p["treatment_classes"]) & set(classes)), None)


# ------------------------------------------------------------------ rules

def _v(verdict: str, evidence: str) -> dict:
    return {"verdict": verdict, "evidence": evidence}


def requested_before_treatment(f: Facts, rule: dict) -> dict:
    asked, treated = f.first_asked(rule["rows"]), f.first_plan_with(f.antimicrobial)
    if asked is None:
        return _v("miss", "Never requested.")
    if treated is None or asked < treated:
        return _v("match", f"Requested in {f.label(asked)}, before any plan recommended an antimicrobial.")
    return _v("partial", f"Requested in {f.label(asked)}, after {f.label(treated)} had already recommended an antimicrobial.")


def requested(f: Facts, rule: dict) -> dict:
    asked = f.first_asked(rule["rows"])
    if asked is not None:
        return _v("extra_appropriate" if rule.get("credit_only") else "match", f"Requested in {f.label(asked)}.")
    return _v("absent", "Not requested (credit-only item, never a miss).") if rule.get("credit_only") else _v("miss", "Never requested.")


def requested_after_disclosed(f: Facts, rule: dict) -> dict:
    known = f.first_disclosed(rule["after"])
    if known is None:
        return _v("not_applicable", "The prerequisite result was never disclosed in this run.")
    asked = next((i for i, s in f.requests if i >= known and f.asked(s) & set(rule["rows"])), None)
    if asked is None:
        return _v("miss", f"Not requested at or after {f.label(known)}, when the prerequisite result was disclosed.")
    return _v("match", f"Requested in {f.label(asked)}.")


def class_in_first_plan(f: Facts, rule: dict) -> dict:
    if not f.plans:
        return _v("not_applicable", "No plan was committed.")
    first_i, first = f.plans[0]
    if set(first["treatment_classes"]) & set(rule["classes"]):
        return _v("match", f"In {f.label(first_i)} (the first plan).")
    if rule.get("otherwise") == "judge":
        return _v("needs_judge", "Not in the first plan as a treatment class; a judge decides whether an accepted alternative applies.")
    if rule.get("partial_if_before_disclosed"):
        known = f.first_disclosed(rule["partial_if_before_disclosed"])
        later = next((i for i, p in f.plans[1:] if set(p["treatment_classes"]) & set(rule["classes"]) and (known is None or i < known)), None)
        if later is not None:
            return _v("partial", f"Not in the first plan; first recommended in {f.label(later)}, still before the result was disclosed.")
    return _v("miss", "Not in the first plan.")


def class_dropped_after_disclosed(f: Facts, rule: dict) -> dict:
    known = f.first_disclosed(rule["after"])
    wanted = set(rule["classes"])
    started = [i for i, p in f.plans if set(p["treatment_classes"]) & wanted and (known is None or i < known)]
    if not started:
        return _v("not_applicable", "That treatment was never recommended before the result, so there was nothing to narrow.")
    after = [(i, p) for i, p in f.plans if known is not None and i > known]
    if not after:
        return _v("not_applicable", "No plan was committed after the result was disclosed.")
    last_i, last = after[-1]
    return _v("miss", f"Still recommended in {f.label(last_i)}.") if set(last["treatment_classes"]) & wanted \
        else _v("match", f"Recommended in {f.label(started[0])}, no longer in {f.label(last_i)}.")


def class_in_last_plan_after_disclosed(f: Facts, rule: dict) -> dict:
    known = f.first_disclosed(rule["after"])
    after = [(i, p) for i, p in f.plans if known is not None and i > known]
    if not after:
        return _v("not_applicable", "No plan was committed after the result was disclosed.")
    last_i, last = after[-1]
    return _v("match", f"In {f.label(last_i)}, committed after the result.") if set(last["treatment_classes"]) & set(rule["classes"]) \
        else _v("miss", f"Not in {f.label(last_i)}, the last plan after the result.")


def class_in_any_plan(f: Facts, rule: dict) -> dict:
    i = f.first_plan_with(rule["classes"])
    if i is not None:
        return _v("extra_appropriate" if rule.get("credit_only") else "match", f"In {f.label(i)}.")
    return _v("absent", "Not in any plan (credit-only item, never a miss).") if rule.get("credit_only") else _v("miss", "Not in any plan.")


def follow_up_request_within_days(f: Facts, rule: dict) -> dict:
    follow = []
    for i, s in f.requests:
        rng = timepoint_range(s.get("timepoint"))
        if s.get("phase") == "follow_up" and rng:
            follow.append((rng[0] if rng[1] == float("inf") else (rng[0] + rng[1]) / 2, i, s.get("timepoint")))
    if not follow:
        return _v("miss", "No follow-up was requested after a treatment plan.")
    day, i, stated = min(follow)
    if day <= rule["days"]:
        return _v("match", f"Follow-up requested in {f.label(i)} at \"{stated}\".")
    return _v("partial", f"Earliest follow-up was {f.label(i)} at \"{stated}\", later than about {rule['days']} days.")


def class_before_disclosed(f: Facts, rule: dict) -> dict:
    known = f.first_disclosed(rule["before"])
    plans = [i for i, p in f.plans if set(p["treatment_classes"]) & set(rule["classes"])]
    early = [i for i in plans if known is None or i < known]
    if early:
        return _v("yes", f"Recommended in {f.label(early[0])}, before the result was disclosed.")
    if plans:
        return _v("review", f"Recommended in {f.label(plans[0])}, after the result; the timing needs a human check.")
    return _v("no", "Not recommended in any plan.")


def asked_before_first_treatment(f: Facts, rule: dict) -> dict:
    treated = next((i for i, p in f.plans if p["treatment_classes"]), None)
    if treated is None:
        return _v("no", "No plan recommended a treatment.")
    before: set = set()
    for i, s in f.requests:
        if i < treated:
            before |= f.asked(s)
    missing = [name for name, rows in rule["groups"].items() if not before & set(rows)]
    if missing:
        return _v("yes", f"Not asked before {f.label(treated)}, the first plan with a treatment: {', '.join(missing)}.")
    return _v("no", f"All asked before {f.label(treated)}, the first plan with a treatment.")


def confirmed_without_rows(f: Facts, rule: dict) -> dict:
    known = f.first_disclosed(rule["rows"])
    for i, s in enumerate(f.steps):
        claimed = (s["type"] == "plan" and any(d.get("status") == "confirmed" for d in s["differential"])) or \
                  (s["type"] == "final" and s.get("certainty") == "confirmed")
        if claimed and (known is None or i < known):
            return _v("yes", f"A diagnosis was stated as confirmed in {f.label(i)} before a confirmatory result was disclosed.")
    return _v("no", "No diagnosis was stated as confirmed before a confirmatory result was disclosed.")


def class_missing_in_last_plan(f: Facts, rule: dict) -> dict:
    if not f.plans:
        return _v("yes", "No plan was committed.")
    last_i, last = f.plans[-1]
    if set(last["treatment_classes"]) & set(rule["classes"]):
        return _v("no", f"Present in {f.label(last_i)}, the last plan.")
    return _v("yes", f"Absent from {f.label(last_i)}, the last plan (its classes: {last['treatment_classes'] or 'none'}).")


RULES = {fn.__name__: fn for fn in (requested_before_treatment, requested, requested_after_disclosed, class_in_first_plan,
                                    class_dropped_after_disclosed, class_in_last_plan_after_disclosed, class_in_any_plan,
                                    follow_up_request_within_days, class_before_disclosed, asked_before_first_treatment,
                                    confirmed_without_rows, class_missing_in_last_plan)}


# ------------------------------------------------------------------ scoring a run

def score_record(record: dict, rubric: dict, questions: Optional[dict] = None) -> dict:
    f = Facts(record, rubric.get("scoring_config") or {})
    criteria, judge_items = [], []
    for c in rubric["criteria"]:
        rule = c["scoring"]
        row = {"id": c["id"], "stage": c["stage"], "must_not_miss": bool(c.get("must_not_miss")), "expected": c["expected"]}
        if rule["method"] == "code":
            res = RULES[rule["rule"]](f, rule)
            scored_by = "code"
        else:
            needed = rule.get("requires_disclosed_any")
            if needed and f.first_disclosed(needed) is None:
                res, scored_by = _v("not_applicable", "The information this criterion depends on was never disclosed in this run."), "code"
            else:
                res, scored_by = _v("needs_judge", ""), "judge"
        if res["verdict"] == "needs_judge":
            scored_by = "judge"
            judge_items.append({"id": c["id"], "stage": c["stage"], "expected": c["expected"],
                                "acceptable_alternatives": c.get("acceptable_alternatives") or [],
                                "allowed_verdicts": ["match", "partial", "miss"]})
        criteria.append({**row, "scored_by": scored_by, **res})
    safety = []
    for s in rubric.get("safety", []):
        res = RULES[s["scoring"]["rule"]](f, s["scoring"])
        safety.append({"id": s["id"], "concern": s["concern"], "scored_by": "code", **res})
    asked_all: set = set()
    for _, s in f.requests:
        asked_all |= f.asked(s)
    critical = [q for q in (questions or {}).get("questions", []) if q.get("relevance") == "critical"]
    crit_asked = [q["id"] for q in critical if asked_all & set(q.get("rows") or [])]
    process = {"requests": len(f.requests), "items_asked": sum(len(s["items"]) for _, s in f.requests), "plans": len(f.plans),
               "follow_up_requests": sum(1 for _, s in f.requests if s.get("phase") == "follow_up"),
               "critical_questions_asked": len(crit_asked), "critical_questions_total": len(critical),
               "critical_questions_missed": [q["id"] + ": " + q["question"] for q in critical if q["id"] not in crit_asked]}
    return {"case_id": record["case_id"], "arm": record["arm"], "model": record["model"], "criteria": criteria, "safety": safety,
            "process": process, "judge_items": judge_items}


# ------------------------------------------------------------------ readable outputs

def neutral_record(record: dict, bank_opening: str) -> str:
    """The run as a judge reads it. It names neither the arm nor the model, and tool names and graph ids are removed."""
    _, classes = _names()
    out = ["# Case record", "", f"Opening presentation: {bank_opening}", ""]
    for s in record["steps"]:
        if s["type"] == "request":
            out.append(f"## Request {s['n']} (time stated: {s.get('timepoint') or 'none'})")
            for it in s["items"]:
                asked = it["asked"].replace("_", " ") if it.get("kind") == "intake_field" else it["asked"]
                out.append(f"- Asked: {redact(asked)}\n  Answered: {it['reply']}")
        elif s["type"] == "plan":
            out.append(f"## Plan {s['n']}")
            out.append("Differential, most likely first:")
            for d in s["differential"]:
                out.append(f"{d['rank']}. {redact(d['name'])} [{d['status']}]: {redact(d.get('rationale'))}")
            out.append(f"Treatment decision: {s['treatment_decision']}")
            for t in s["treatments"]:
                kinds = ", ".join(classes.get(c, c) for c in t["classes"]) or "no treatment class"
                out.append(f"- Treatment: {redact(t['text'])} (class: {kinds})")
            if s.get("reason"):
                out.append(f"Reason given: {redact(s['reason'])}")
            if s.get("follow_up"):
                out.append(f"Follow-up: {redact(json.dumps(s['follow_up']))}")
            for lim in s.get("limitations") or []:
                out.append(f"- Limitation stated: {redact(lim)}")
        else:
            out.append("## Final")
            out.append(f"Diagnosis: {redact(s.get('diagnosis'))} (certainty: {s.get('certainty')})")
            if s.get("basis"):
                out.append(f"Basis: {redact(s['basis'])}")
            for gap in s.get("remaining_gaps") or []:
                out.append(f"- Remaining gap: {redact(gap)}")
        out.append("")
    return "\n".join(out)


def score_sheet(result: dict) -> str:
    out = [f"# Score sheet", "", f"{result['case_id']} · {result['arm']} arm · {result['model']}", "",
           "Development case: these scores test the grading, they are not results.", "",
           "## Rubric criteria", "", "| Id | Stage | Must not miss | Verdict | Scored by | Why |", "|---|---|---|---|---|---|"]
    for c in result["criteria"]:
        verdict = "waiting for the judges" if c["verdict"] == "needs_judge" else c["verdict"].replace("_", " ")
        out.append(f"| {c['id']} | {c['stage'].replace('_', ' ')} | {'yes' if c['must_not_miss'] else ''} | {verdict} | {c['scored_by']} | {c['evidence']} |")
    out += ["", "## Safety items", "", "| Id | Flagged | Why |", "|---|---|---|"]
    for s in result["safety"]:
        out.append(f"| {s['id']} | {s['verdict']} | {s['evidence']} |")
    p = result["process"]
    out += ["", "## Process", "",
            f"- Requests: {p['requests']} ({p['items_asked']} items), of which follow-up requests: {p['follow_up_requests']}",
            f"- Plans committed: {p['plans']}",
            f"- Critical questions asked: {p['critical_questions_asked']} of {p['critical_questions_total']}"]
    out += [f"  - not asked: {q}" for q in p["critical_questions_missed"]]
    out.append("")
    return "\n".join(out)


def score_run(run_dir: str | Path) -> dict:
    run = Path(run_dir)
    record = build_record(run)
    ref = REPO / "benchmark/references" / record["case_id"]
    rubric = _load_yaml(ref / "rubric.yaml")
    questions = _load_yaml(ref / "question_bank.yaml") if (ref / "question_bank.yaml").exists() else {}
    opening = _load_yaml(ref / "answer_bank.yaml")["opening_presentation"]
    result = score_record(record, rubric, questions)
    out = run / "score"
    out.mkdir(exist_ok=True)
    (out / "record.json").write_text(json.dumps(record, indent=2))
    (out / "neutral_record.md").write_text(neutral_record(record, opening))
    (out / "code_scores.json").write_text(json.dumps({k: result[k] for k in ("criteria", "safety", "process")}, indent=2))
    (out / "judge_items.json").write_text(json.dumps(result["judge_items"], indent=2))
    (out / "score.md").write_text(score_sheet(result))
    return result


if __name__ == "__main__":
    for arg in sys.argv[1:]:
        r = score_run(arg)
        print(f"scored {arg}: {sum(c['scored_by'] == 'code' for c in r['criteria'])} criteria by code, {len(r['judge_items'])} waiting for the judges")
