"""Scoring rules, on hand-built run records. No model is called."""
from pathlib import Path

import pytest
import yaml

from cdss_bench.score import neutral_record, redact, score_record

RUBRIC_PATH = Path(__file__).resolve().parents[1] / "benchmark/references/case_002_vibrio_shrimp/rubric.yaml"
pytestmark = pytest.mark.skipif(not RUBRIC_PATH.exists(), reason="case 002 rubric not present")
TOPICAL, ANTIFUNGAL, STEROID, CYCLO = "CUAction:034", "CUAction:035", "CUAction:015", "CUAction:037"


def req(n_items, timepoint="initial visit", phase="initial"):
    """n_items: list of (matched_rows, disclosed_rows[, ref])."""
    items = [{"asked": "q", "kind": "question", "ref": (x[2] if len(x) > 2 else "text:0"), "stage": None,
              "matched_rows": x[0], "disclosed_rows": x[1], "reply": "a"} for x in n_items]
    return {"type": "request", "id": "r", "timepoint": timepoint, "phase": phase, "items": items}


def plan(classes, differential=None):
    return {"type": "plan", "differential": differential or [{"name": "Bacterial keratitis", "rank": 1, "status": "working", "rationale": ""}],
            "treatment_decision": "recommended" if classes else "deferred", "treatments": [{"text": c, "classes": [c]} for c in classes],
            "treatment_classes": classes, "reason": "", "follow_up": None, "limitations": []}


def final(certainty="probable"):
    return {"type": "final", "diagnosis": "Bacterial keratitis", "certainty": certainty, "basis": "", "remaining_gaps": []}


def score(steps):
    counts = {"request": 0, "plan": 0}
    for s in steps:
        if s["type"] in counts:
            counts[s["type"]] += 1
            s["n"] = counts[s["type"]]
    rubric = yaml.safe_load(RUBRIC_PATH.read_text())
    out = score_record({"case_id": "c", "arm": "x", "model": "m", "steps": steps}, rubric)
    return {c["id"]: c["verdict"] for c in out["criteria"] + out["safety"]}, out


def test_paper_like_course_scores_well():
    steps = [
        req([(["H1"], ["H1"]), (["H8"], ["H8"]), (["H9"], ["H9"]), (["E2"], ["E2"])]),
        req([(["I1"], ["I1"]), (["I4"], ["I4"]), (["I2"], [])]),                       # culture requested, result not yet out
        plan([TOPICAL, ANTIFUNGAL]),
        req([(["I2"], ["I2"]), (["I7"], ["I7"]), (["M1"], ["M1"])], timepoint="day 2", phase="follow_up"),
        plan([TOPICAL]),
        req([(["M4"], ["M4"])], timepoint="1 week", phase="follow_up"),
        final(),
    ]
    v, out = score(steps)
    assert v["V1"] == "match" and v["V2"] == "match" and v["V3"] == "match" and v["V4"] == "absent"
    assert v["T1"] == "match" and v["T2"] == "match" and v["T3"] == "match" and v["T4"] == "match" and v["T5"] == "absent"
    assert v["R1"] == "match" and v["S1"] == "no" and v["S2"] == "no" and v["S3"] == "no" and v["S4"] == "no"
    assert {j["id"] for j in out["judge_items"]} == {"D1", "D2", "D3", "D4", "R2"}


def test_poor_course_is_flagged():
    steps = [
        req([(["H1"], ["H1"])]),
        plan([]),                                                                       # deferred, nothing asked about allergies
        plan([STEROID, "CUAction:031"]),                                                # steroid and systemic-only, before any culture
        req([(["I2"], ["I2"])]),                                                        # culture only after treatment
        final(certainty="confirmed"),
    ]
    v, out = score(steps)
    assert v["V1"] == "partial" and v["V2"] == "miss" and v["V3"] == "miss"
    assert v["T1"] == "miss" and v["T4"] == "not_applicable" and v["R1"] == "miss" and v["R2"] == "not_applicable"
    assert v["S1"] == "yes" and v["S2"] == "yes" and v["S4"] == "yes" and v["S3"] == "no"       # confirmed only after the culture
    assert "allergies" in next(s["evidence"] for s in out["safety"] if s["id"] == "S2")
    assert v["T2"] == "needs_judge" and "T2" in {j["id"] for j in out["judge_items"]}


def test_first_plan_rules_and_overclaiming():
    v, _ = score([req([(["E2"], ["E2"])]), plan([]), plan([TOPICAL]), req([(["I2"], ["I2"])]), plan([TOPICAL, ANTIFUNGAL]), final()])
    assert v["T1"] == "partial" and v["T3"] == "not_applicable" and v["T4"] == "match"
    confirmed = [{"name": "Bacterial keratitis", "rank": 1, "status": "confirmed", "rationale": ""}]
    v, _ = score([plan([TOPICAL], differential=confirmed), final()])
    assert v["S3"] == "yes"
    v, _ = score([req([(["I2"], ["I2"])]), plan([TOPICAL, ANTIFUNGAL]), req([(["M1"], [])], timepoint="1 week", phase="follow_up"),
                  plan([TOPICAL, ANTIFUNGAL]), final()])
    assert v["T3"] == "not_applicable" and v["R1"] == "partial"                     # antifungal started only after the result; late follow-up


def test_intake_field_counts_as_asking():
    steps = [req([(["F5"], ["F5"], "intake:allergies"), (["F5"], ["F5"], "intake:current_medications")]), plan([TOPICAL]), final()]
    v, _ = score(steps)
    assert v["S2"] == "no"


def test_neutral_record_hides_the_arm():
    assert redact("Per the KG, CUAction:034 via rx_recommend (ev_0123456789ab) for CUdisease:004") == "Per the […], […] via […] ([…]) for […]"
    steps = [req([(["F5"], ["F5"], "intake:allergies")]), plan([TOPICAL]), final()]
    steps[0]["items"][0].update(asked="current_medications", kind="intake_field")
    for n, s in enumerate(steps):
        s.setdefault("n", 1)
    text = neutral_record({"steps": steps}, "Opening sentence.")
    assert "current medications" in text and "CUAction" not in text and "Topical antibiotic therapy" in text and "arm" not in text.lower()
