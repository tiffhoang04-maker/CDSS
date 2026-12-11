"""Benchmark run loop: both arm drivers, the run folder and the safety limits, with scripted stand-ins for the model
under test, the matcher and the server export. No model is called."""
import json
from pathlib import Path

import pytest

from cdss_bench.answer_bank import AnswerBank
from cdss_bench.arm_kg import run_kg
from cdss_bench.arm_llm_only import extract_block, item_stage, load_instructions, run_llm_only, validate
from cdss_bench.disclosure import DisclosureSession, MatcherError, RoutingCache
from cdss_bench.runlib import Limits, RunRecorder
from cdss_bench.session import TestedModelError, Turn
from cdss_bench.treatment import TreatmentClassifier, build_classifier_prompt, load_classes, treatment_text

BANK_PATH = Path(__file__).resolve().parents[1] / "benchmark/references/case_002_vibrio_shrimp/answer_bank.yaml"
pytestmark = pytest.mark.skipif(not BANK_PATH.exists(), reason="case 002 answer bank not present")


class FakeSession:
    def __init__(self, replies, cost_per_turn=0.01, fail_on=None):
        self.replies, self.sent = list(replies), []
        self.turns, self.total_cost_usd, self.cost_per_turn = 0, 0.0, cost_per_turn
        self.startup, self.fail_on = {"tools": [], "mcp_servers": []}, fail_on

    def send(self, text):
        self.sent.append(text)
        if self.fail_on is not None and self.turns == self.fail_on:
            raise TestedModelError("usage_limit_reached", "You've hit your limit")
        reply = self.replies[self.turns]
        self.turns += 1
        self.total_cost_usd += self.cost_per_turn
        return Turn(text=reply, cost_usd=self.cost_per_turn)


def block(obj):
    return "Reasoning here.\n```json\n" + json.dumps(obj) + "\n```"


def request(items, timepoint="initial visit", differential=None):
    out = {"turn": "request", "timepoint": timepoint, "items": [{"type": t, "ask": a} for t, a in items]}
    if differential:
        out["working_differential"] = differential
    return block(out)


PLAN = block({"turn": "plan", "differential": [{"diagnosis": "bacterial keratitis", "status": "working", "rationale": "trauma"}],
              "treatment_decision": "recommended",
              "treatments": [{"agent": "moxifloxacin 0.5%", "route": "topical", "regimen": "hourly"}],
              "follow_up": {"when": "day 2", "reassess": ["slit lamp"]}, "limitations": ["no culture yet"]})
FINAL = block({"turn": "final", "final_diagnosis": "bacterial keratitis", "certainty": "probable", "basis": "exam", "remaining_gaps": []})

ROUTES = {"Any eye injury?": ["H1"], "Slit lamp examination": ["E2"], "Corneal culture": ["I2"], "Slit lamp examination now": ["M4"],
          "Any allergies?": ["H8"]}


def matcher(text, catalogue):
    return ROUTES.get(text, [])


def classifier_call(text, catalogue):
    return ["CUAction:034"] if "moxifloxacin" in text else []


@pytest.fixture()
def bank():
    return AnswerBank.from_yaml(BANK_PATH)


def setup_run(bank, tmp_path, semantic=matcher):
    rec = RunRecorder(tmp_path / "run", {"case_id": bank.case_id, "arm": "test", "tested_model": {"model": "fake"}})
    disclosure = DisclosureSession(bank, semantic_matcher=semantic, match_mode="semantic_first",
                                   routing_cache=RoutingCache(tmp_path / "run" / "routing_cache.json", {"t": 1}))
    return rec, disclosure


def read_jsonl(path):
    return [json.loads(line) for line in Path(path).read_text().splitlines() if line.strip()]


# ---------------------------------------------------------------- reply format

def test_extract_and_validate_blocks():
    b, problem = extract_block(PLAN)
    assert problem == "" and b["turn"] == "plan" and validate(b) == ""
    assert extract_block("no block here")[1] == "no JSON block found"
    assert "not valid JSON" in extract_block("```json\n{bad}\n```")[1]
    assert extract_block('first ```json\n{"turn": "final", "final_diagnosis": "x"}\n``` then ```json\n{"turn": "request", "items": []}\n```')[0]["turn"] == "request"
    assert validate({"turn": "request", "items": []}) and validate({"turn": "request", "items": [{"type": "treatment", "ask": "x"}]})
    assert validate({"turn": "plan", "differential": [{"diagnosis": "x"}], "treatment_decision": "recommended", "treatments": []})
    assert validate({"turn": "plan", "differential": [{"diagnosis": "x"}], "treatment_decision": "deferred"}) == ""
    assert validate({"turn": "final"}) and validate({"turn": "other"})


def test_item_stage_matches_server_staging():
    assert item_stage("history", False) == "intake_history" and item_stage("examination", False) == "initial_assessment"
    assert item_stage("history", True) == "monitoring" and item_stage("examination", True) == "monitoring"
    assert item_stage("investigation", False) == item_stage("investigation", True) == "investigation"


def test_instructions_give_no_case_or_class_hints():
    text = load_instructions().lower()
    for word in ("corneal", "ulcer", "keratitis", "antifungal", "corticosteroid", "antibacterial", "culture", "allerg"):
        assert word not in text


# ---------------------------------------------------------------- LLM-only arm

def test_llm_only_run_end_to_end(bank, tmp_path):
    replies = [
        request([("history", "Any eye injury?"), ("history", "Any allergies?")]),
        request([("examination", "Slit lamp examination"), ("investigation", "Corneal culture")], differential=["bacterial keratitis"]),
        request([("history", "Any eye injury?")]),                       # third request in a row: refused
        PLAN,
        request([("examination", "Slit lamp examination now")], timepoint="1 week"),
        FINAL,
    ]
    session = FakeSession(replies)
    rec, disclosure = setup_run(bank, tmp_path)
    result = run_llm_only(bank, session, disclosure, TreatmentClassifier(classifier_call), rec, Limits())
    assert result["status"] == "completed" and result["plans_committed"] == 1 and result["request_turns"] == 3
    assert session.sent[0] == bank.opening_presentation
    assert session.sent[1].startswith("Answers to your request:") and bank.row("H1").answer in session.sent[1]
    assert bank.row("E2").answer in session.sent[2] and bank.row("I2").answer in session.sent[2]
    assert "Send a plan" in session.sent[3] and session.sent[4].startswith("Plan recorded")
    assert bank.row("M4").answer in session.sent[5]                      # follow-up unlocked by the classified treatment
    run = tmp_path / "run"
    manifest = json.loads((run / "manifest.json").read_text())
    assert manifest["status"] == "completed" and manifest["end_reason"] == "final_turn"
    decisions = json.loads((run / "decisions.json").read_text())
    assert [d["turn"] for d in decisions] == ["request", "request", "plan", "request", "final"]
    assert decisions[2]["treatment_classes"] == ["CUAction:034"] and decisions[3]["item_stages"] == ["monitoring"]
    assert [e["kind"] for e in read_jsonl(run / "protocol_events.jsonl")] == ["round_limit"]
    assert len(read_jsonl(run / "simulator_log.jsonl")) == 5 and (run / "transcript.md").read_text().count("## ") == 12
    assert json.loads((run / "routing_cache.json").read_text())["entries"]


def test_llm_only_follow_up_withheld_without_eligible_treatment(bank, tmp_path):
    plan = json.loads(PLAN.split("```json\n")[1].split("\n```")[0])
    plan["treatments"] = [{"agent": "oral ibuprofen", "route": "oral", "regimen": "as needed"}]
    session = FakeSession([block(plan), request([("examination", "Slit lamp examination now")], timepoint="1 week"), FINAL])
    rec, disclosure = setup_run(bank, tmp_path)
    run_llm_only(bank, session, disclosure, TreatmentClassifier(classifier_call), rec, Limits())
    assert bank.row("M4").answer not in session.sent[2] and bank.default_answer in session.sent[2]


def test_llm_only_rules_and_format_errors(bank, tmp_path):
    replies = ["I think it is keratitis.", request([("investigation", "Corneal culture")]), FINAL, PLAN, FINAL]
    session = FakeSession(replies)
    rec, disclosure = setup_run(bank, tmp_path)
    result = run_llm_only(bank, session, disclosure, TreatmentClassifier(classifier_call), rec, Limits(max_consecutive_problems=4))
    assert result["status"] == "completed"
    assert "could not be read" in session.sent[1] and "working_differential" in session.sent[2] and "at least one plan" in session.sent[3]
    kinds = [e["kind"] for e in read_jsonl(tmp_path / "run" / "protocol_events.jsonl")]
    assert kinds == ["format_error", "missing_differential", "final_without_plan"]


def test_llm_only_stops_when_stalled_or_over_limits(bank, tmp_path):
    rec, disclosure = setup_run(bank, tmp_path)
    result = run_llm_only(bank, FakeSession(["nope"] * 10), disclosure, TreatmentClassifier(classifier_call), rec, Limits())
    assert result["status"] == "stalled" and result["end_reason"] == "consecutive_problems" and result["model_turns"] == 3
    rec2 = RunRecorder(tmp_path / "run2", {"case_id": "x", "arm": "t", "tested_model": {}})
    many = [request([("history", "Any allergies?")]), PLAN] * 10
    result = run_llm_only(bank, FakeSession(many), DisclosureSession(bank, semantic_matcher=matcher, match_mode="semantic_first"),
                          TreatmentClassifier(classifier_call), rec2, Limits(max_model_turns=4))
    assert result["status"] == "stopped_limit" and result["end_reason"] == "max_model_turns" and result["model_turns"] == 4
    rec3 = RunRecorder(tmp_path / "run3", {"case_id": "x", "arm": "t", "tested_model": {}})
    result = run_llm_only(bank, FakeSession(many, cost_per_turn=3.0), DisclosureSession(bank, semantic_matcher=matcher, match_mode="semantic_first"),
                          TreatmentClassifier(classifier_call), rec3, Limits(max_cost_usd=5.0))
    assert result["status"] == "stopped_limit" and result["end_reason"] == "max_cost" and result["model_turns"] == 2


def test_llm_only_invalid_runs_say_why(bank, tmp_path):
    def failing(text, catalogue):
        raise MatcherError("usage_limit_reached", "You've hit your limit · resets 3pm")

    rec, disclosure = setup_run(bank, tmp_path, semantic=failing)
    result = run_llm_only(bank, FakeSession([request([("history", "Any allergies?")])]), disclosure,
                          TreatmentClassifier(classifier_call), rec, Limits())
    assert result["status"] == "invalid" and result["end_reason"] == "usage_limit_reached" and "resets 3pm" in result["end_message"]
    rec2 = RunRecorder(tmp_path / "run2", {"case_id": "x", "arm": "t", "tested_model": {}})
    result = run_llm_only(bank, FakeSession([PLAN], fail_on=0), DisclosureSession(bank), TreatmentClassifier(classifier_call), rec2, Limits())
    assert result["status"] == "invalid" and "model under test" in result["end_message"]
    rec3 = RunRecorder(tmp_path / "run3", {"case_id": "x", "arm": "t", "tested_model": {}})
    result = run_llm_only(bank, FakeSession([PLAN]), DisclosureSession(bank), TreatmentClassifier(failing), rec3, Limits())
    assert result["status"] == "invalid" and "treatment classifier" in result["end_message"]


# ---------------------------------------------------------------- treatment classifier

def test_treatment_classifier_caches_and_filters():
    calls = []

    def call(text, catalogue):
        calls.append(text)
        return ["CUAction:034", "CUAction:999"]

    clf = TreatmentClassifier(call)
    per, classes = clf.classify_plan([{"agent": "Moxifloxacin", "route": "topical"}, {"agent": "moxifloxacin", "route": "topical"}, {}])
    assert classes == ("CUAction:034",) and len(calls) == 1 and clf.log[0]["rejected"] == ["CUAction:999"]
    assert treatment_text({"agent": "x", "regimen": "hourly"}) == "agent: x; regimen: hourly"
    assert len(load_classes()) == 18
    prompt = build_classifier_prompt("agent: x", clf.catalogue)
    assert "Topical antibiotic therapy" in prompt and "Do not judge whether the treatment is appropriate" in prompt


# ---------------------------------------------------------------- KG arm

def kg_item(request_id, ref, kind, stage, text, timepoint=None):
    return {"request_event_id": request_id, "timepoint": timepoint, "ref": ref, "kind": kind, "stage": stage, "text": text}


def test_kg_run_end_to_end(bank, tmp_path):
    first = [kg_item("ev1", "ExMCaction:65", "action", "initial_assessment", "Slit lamp examination"),
             kg_item("ev1", "question:0", "question", "intake_history", "Any eye injury?"),
             kg_item("ev1", "intake:allergies", "intake_field", "intake_history", "allergies")]
    plan = {"event_id": "p1", "recommendation_status": "recommended", "decision_point": 1, "treatment_classes": ["CUAction:034"]}
    states = [
        {"open_items": first, "has_plan": False, "plan_count": 0, "request_count": 1},
        {"open_items": first[:1], "has_plan": False, "plan_count": 0, "request_count": 1},        # one answer not recorded yet
        {"open_items": [], "has_plan": True, "plan_count": 1, "active_plan": plan, "request_count": 1},
        {"open_items": [kg_item("ev2", "ExMCaction:65", "action", "monitoring", "Slit lamp examination", "1 week")],
         "has_plan": True, "plan_count": 1, "active_plan": plan, "request_count": 2},
        {"open_items": [], "has_plan": True, "plan_count": 1, "active_plan": plan, "request_count": 2},      # idle turn
        {"open_items": [], "has_plan": True, "plan_count": 1, "active_plan": plan, "request_count": 2, "finalized": True},
    ]
    calls = []

    def export(bundle=False):
        if bundle:
            return {"bundle": {"events": []}}
        calls.append(1)
        return states[len(calls) - 1]

    session = FakeSession(["t"] * 6)
    rec, disclosure = setup_run(bank, tmp_path)
    result = run_kg(bank, session, disclosure, rec, Limits(), export)
    assert result["status"] == "completed" and result["end_reason"] == "case_finalized" and result["plans_committed"] == 1
    assert session.sent[0] == bank.opening_presentation
    assert bank.row("E2").answer in session.sent[1] and bank.row("H1").answer in session.sent[1] and bank.row("F5").answer in session.sent[1]
    assert session.sent[2].startswith("These requested items are still open") and bank.row("E2").answer in session.sent[2]
    assert session.sent[3].startswith("Plan recorded")
    assert bank.row("M4").answer in session.sent[4] and bank.row("E2").answer not in session.sent[4]
    assert session.sent[5].startswith("No request is open")
    log = read_jsonl(tmp_path / "run" / "simulator_log.jsonl")
    assert [e["path"] for e in log] == ["exact_action", "semantic", "exact_intake", "exact_action"]
    assert log[0]["crosscheck"]["agrees_with_exact"] is True          # the matcher routed the action's name to the same row
    assert [e["kind"] for e in read_jsonl(tmp_path / "run" / "protocol_events.jsonl")] == ["answers_not_recorded", "idle_turn"]
    assert (tmp_path / "run" / "server_export.json").exists()


def test_kg_run_stalls_and_reports_model_failure(bank, tmp_path):
    rec, disclosure = setup_run(bank, tmp_path)
    idle = {"open_items": [], "has_plan": False, "plan_count": 0}
    result = run_kg(bank, FakeSession(["t"] * 10), disclosure, rec, Limits(), lambda bundle=False: idle)
    assert result["status"] == "stalled" and result["model_turns"] == 3
    rec2 = RunRecorder(tmp_path / "run2", {"case_id": "x", "arm": "t", "tested_model": {}})
    result = run_kg(bank, FakeSession(["t"], fail_on=0), DisclosureSession(bank), rec2, Limits(), lambda bundle=False: idle)
    assert result["status"] == "invalid" and result["end_reason"] == "usage_limit_reached"


# ---------------------------------------------------------------- session wrapper, against a stand-in CLI

def make_cli(tmp_path, tools="[]", servers="[]"):
    """A stand-in for the CLI: echoes stdin back, reports a running cost total like the real one, and lists the given tools."""
    script = tmp_path / "fake_cli.py"
    script.write_text(f'''#!/usr/bin/env python3
import json, sys, pathlib
state = pathlib.Path({str(tmp_path / "count")!r})
n = int(state.read_text()) + 1 if state.exists() else 1
state.write_text(str(n))
text = sys.stdin.read()
print(json.dumps({{"type": "system", "subtype": "init", "session_id": "s-1", "tools": {tools}, "mcp_servers": {servers}, "model": "fake"}}))
print(json.dumps({{"type": "assistant", "message": {{"content": [{{"type": "text", "text": "echo: " + text}}]}}}}))
print(json.dumps({{"type": "result", "is_error": "--resume" in sys.argv and "FAIL" in text, "result": "echo: " + text,
                  "total_cost_usd": 0.01 * n, "usage": {{"output_tokens": 3}}}}))
''')
    script.chmod(0o755)
    return str(script)


def test_session_reports_per_turn_cost_and_passes_text_on_stdin(tmp_path):
    from cdss_bench.session import ClaudeSession
    s = ClaudeSession("fake", "system prompt", cli=make_cli(tmp_path))
    first = s.send("- starts with a dash")
    second = s.send("second")
    assert first.text == "echo: - starts with a dash" and s.session_id == "s-1" and s.turns == 2
    assert first.cost_usd == pytest.approx(0.01) and second.cost_usd == pytest.approx(0.01)      # not 0.01 then 0.02
    assert s.total_cost_usd == pytest.approx(0.02) and "--resume" in s._argv()
    with pytest.raises(TestedModelError):
        s.send("FAIL")


def test_session_refuses_a_launch_that_is_not_confined(tmp_path):
    from cdss_bench.session import ClaudeSession
    with pytest.raises(TestedModelError) as err:
        ClaudeSession("fake", "p", cli=make_cli(tmp_path, tools='["Bash"]')).send("hi")
    assert err.value.reason == "launch_not_confined"
    kg = ClaudeSession("fake", "p", cli=make_cli(tmp_path, tools='["mcp__cdss-kg__kg_schema", "WebSearch"]',
                                                 servers='[{"name": "cdss-kg", "status": "connected"}]'),
                       mcp_config="x.json", allowed_tool_prefix="mcp__cdss-kg__")
    with pytest.raises(TestedModelError):
        kg.send("hi")
    ok = ClaudeSession("fake", "p", cli=make_cli(tmp_path, tools='["mcp__cdss-kg__kg_schema"]',
                                                 servers='[{"name": "cdss-kg", "status": "connected"}]'),
                       mcp_config="x.json", allowed_tool_prefix="mcp__cdss-kg__")
    assert ok.send("hi").text == "echo: hi"
