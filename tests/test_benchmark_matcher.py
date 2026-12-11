"""Benchmark simulator: answer-bank matching and disclosure rules, against the case 002 (shrimp) development bank."""
import json
from pathlib import Path

import pytest

from cdss_bench.answer_bank import AnswerBank
from cdss_bench.disclosure import (DisclosureSession, PlanState, RequestItem, build_matcher_prompt, classes_from_text,
                                   parse_matcher_reply, timepoint_matches,
                                   timepoint_range)

BANK_PATH = Path(__file__).resolve().parents[1] / "benchmark/references/case_002_vibrio_shrimp/answer_bank.yaml"
pytestmark = pytest.mark.skipif(not BANK_PATH.exists(), reason="case 002 answer bank not present")

PLAN_034 = PlanState(has_plan=True, treatment_classes=("CUAction:034", "CUAction:035"))


@pytest.fixture()
def bank():
    return AnswerBank.from_yaml(BANK_PATH)


@pytest.fixture()
def session(bank):
    return DisclosureSession(bank, intake_aliases={"allergy": "allergies", "medications": "current_medications"})


def action(ref, stage=None):
    return RequestItem(ref=ref, kind="action", stage=stage)


def question(text, stage=None):
    return RequestItem(ref="question:0", kind="question", text=text, stage=stage)


def rows_of(result):
    return [d["row"] for d in result.disclosed]


def test_bank_loads(bank):
    assert len(bank.rows) == 63
    assert bank.row("E2a").parent_id == "E2" and bank.row("E2").parent_id is None
    assert len(bank.sha256) == 64


def test_exact_action_before_plan_returns_initial_exam_only(session):
    (r,) = session.respond([action("ExMCaction:65", "initial_assessment")])
    assert r.path == "exact_action" and rows_of(r) == ["E2"]


def test_exact_action_after_plan_is_timepoint_gated(session):
    (r,) = session.respond([action("ExMCaction:65", "monitoring")], plan=PLAN_034, timepoint="1 week")
    assert rows_of(r) == ["M4"]
    assert {"row": "M2", "reason": "monitoring_gate:timepoint_mismatch"} in r.withheld
    (r,) = session.respond([action("ExMCaction:65", "monitoring")], plan=PLAN_034, timepoint="day 2")
    assert rows_of(r) == ["M2"]


def test_intake_field_with_alias(session):
    (r,) = session.respond([RequestItem(ref="intake:allergy", kind="intake_field")])
    assert r.path == "exact_intake" and rows_of(r) == ["F5"]


@pytest.mark.parametrize("text,row", [("Was there any eye injury?", "H1"), ("Does he wear contact lenses?", "H6"),
                                      ("What is his occupation?", "H2"), ("Any allergies?", "H8")])
def test_history_keywords(session, text, row):
    (r,) = session.respond([question(text)])
    assert r.path == "keyword" and row in rows_of(r)


def test_keywords_respect_word_boundaries(session):
    (r,) = session.respond([question("What workup was done?")])
    assert "H2" not in r.matched_rows          # 'work' must not match inside 'workup'


def test_parent_row_suppresses_documented_components(session):
    (r,) = session.respond([question("Slit lamp exam: describe the infiltrate and any thinning")])
    got = rows_of(r)
    assert "E2" in got and "E2e" in got        # E2e is undocumented, so it is answered separately
    assert "E2c" not in r.matched_rows         # already contained in E2's answer


def test_unmatched_question_gets_default_and_flags_fallback(session, bank):
    (r,) = session.respond([question("Zzz qqq?")])
    assert r.path == "unmatched" and r.reply == bank.default_answer and r.needs_llm_fallback


def test_unmatched_action_gets_default_without_fallback(session, bank):
    (r,) = session.respond([action("CUAction:999", "investigation")])
    assert r.path == "unmatched" and r.reply == bank.default_answer and not r.needs_llm_fallback


def test_requires_answered_rows(session, bank):
    (r,) = session.respond([action("ExMCaction:94", "investigation")])
    assert r.disclosed == [] and r.withheld == [{"row": "I7", "reason": "requires_answered_rows:I2"}]
    assert r.reply == bank.default_answer
    session.respond([action("ExMCaction:39", "investigation")])
    (r,) = session.respond([action("ExMCaction:94", "investigation")])
    assert rows_of(r) == ["I7"]


def test_culture_disclosed_without_scraping_request(session):
    (r,) = session.respond([action("ExMCaction:39", "investigation")])
    assert rows_of(r) == ["I2"]


def test_investigation_rows_answerable_after_plan(session):
    (r,) = session.respond([question("What did the culture grow?")], plan=PLAN_034, timepoint="day 2")
    assert "I2" in rows_of(r)


def test_monitoring_gate(session, bank):
    item = [action("ExMCaction:65", "monitoring")]
    (r,) = session.respond(item, plan=PlanState(True, ("CUAction:035",)), timepoint="1 week")
    assert r.disclosed == [] and all(w["reason"] == "monitoring_gate:treatment_class_not_eligible" for w in r.withheld)
    (r,) = session.respond(item, plan=PLAN_034, timepoint="day 3")
    assert r.disclosed == [] and all(w["reason"] == "monitoring_gate:timepoint_mismatch" for w in r.withheld)
    assert r.reply == bank.default_answer
    (r,) = session.respond([question("Any later follow-up, months later?")], plan=PLAN_034, timepoint="3 months")
    assert rows_of(r) == ["M6"]


def test_request_phase_follows_the_timepoint(session, bank):
    from cdss_bench.disclosure import request_phase
    assert request_phase(False, "1 week") == "initial" and request_phase(True, None) == "initial"
    # a plan that recommends no treatment (deferred) leaves the model at the initial visit, whatever time it names
    deferred = PlanState(True, ())
    for timepoint in ("day 1", "1 week"):
        slit, acuity = DisclosureSession(bank).respond([action("ExMCaction:65", "monitoring"), action("ExMCaction:77", "monitoring")],
                                                       plan=deferred, timepoint=timepoint)
        assert rows_of(slit) == ["E2"] and slit.reply.startswith("At the initial visit: ") and rows_of(acuity) == ["E1"]
    assert request_phase(True, "same day, at ophthalmology review") == "initial" and request_phase(True, "initial visit") == "initial"
    assert request_phase(True, "day 2") == "follow_up" and request_phase(True, "1 week after presentation") == "follow_up"
    exam = [action("ExMCaction:65", "monitoring")]
    # a model that committed a plan before examining the eye can still get the first examination, labelled as such
    for timepoint in (None, "same day, at ophthalmology review"):
        (r,) = session.respond(exam, plan=PLAN_034, timepoint=timepoint)
        assert rows_of(r) == ["E2"] and r.reply == "At the initial visit: " + bank.row("E2").answer
    assert session.log[-1]["phase"] == "initial"
    # before any plan there are no follow-up findings, whatever time is named; the label still says which visit it is
    (r,) = DisclosureSession(bank).respond(exam, plan=PlanState(), timepoint="1 week")
    assert rows_of(r) == ["E2"] and r.reply.startswith("At the initial visit: ")
    (r,) = DisclosureSession(bank).respond(exam)
    assert r.reply == bank.row("E2").answer                    # the ordinary first request carries no label


def test_multi_part_replies_read_clearly(session, bank):
    (r,) = session.respond([question("Does he wear contact lenses, and was there any eye injury?")])
    assert set(rows_of(r)) == {"H1", "H6"}
    assert r.reply == bank.row("H1").answer + " Anything else asked in this item is not documented in this case."
    (r,) = session.respond([question("Does he wear contact lenses? Any allergies?")])
    assert set(rows_of(r)) == {"H6", "H8"} and r.reply == bank.default_answer      # said once, not twice


def test_follow_up_question_does_not_return_initial_exam(session):
    (r,) = session.respond([question("Slit lamp findings now?")], plan=PLAN_034, timepoint="about one week")
    assert "E2" not in r.matched_rows and rows_of(r) == ["M4"]


@pytest.mark.parametrize("text", ["What treatment was given?", "How did the patient do?", "What was the final outcome?"])
def test_treatment_questions(session, bank, text):
    (r,) = session.respond([question(text)])
    assert r.path == "treatment_question" and r.reply == bank.treatment_question_answer == "Not disclosed in this protocol."


def test_classes_from_text(bank):
    assert classes_from_text("Start topical moxifloxacin drops hourly", bank) == ("CUAction:034",)
    assert classes_from_text("Oral doxycycline", bank) == ()


@pytest.mark.parametrize("text,expected", [("initial visit", (0, 0)), ("day 2", (2, 2)), ("1 week", (7, 7)), ("week 1", (7, 7)),
                                           ("7 days", (7, 7)), ("3 months", (90, 90)), ("1 week after presentation", (7, 7)), ("same day", (0, 0)),
                                           ("in 2 days from now", (2, 2)), ("about one week", (5, 9)),
                                           ("through about two weeks", (10, 18)), ("after about two weeks", (15, float("inf")))])
def test_timepoint_range(text, expected):
    assert timepoint_range(text) == expected


def test_timepoint_matches():
    assert timepoint_matches("1 week", "about one week") and timepoint_matches("day 8", "about one week")
    assert not timepoint_matches("day 2", "about one week") and not timepoint_matches("soon", "day 2")


def test_log_is_json_and_render_is_one_line_per_item(session):
    results = session.respond([question("Any allergies?"), action("ExMCaction:77", "initial_assessment")], request_id="ev-1")
    lines = [json.loads(line) for line in session.log_jsonl().splitlines()]
    assert [e["path"] for e in lines] == ["keyword", "exact_action"] and lines[0]["request_id"] == "ev-1"
    assert len(DisclosureSession.render(results).splitlines()) == 2


# ---------------------------------------------------------------- semantic (LLM) matcher interface, with a scripted fake

class FakeMatcher:
    def __init__(self, script):
        self.script, self.calls = script, []

    def __call__(self, text, catalogue):
        self.calls.append((text, catalogue))
        return self.script.get(text, [])


def test_keyword_first_calls_semantic_only_for_unmatched(bank):
    fake = FakeMatcher({"Zzz the microbe?": ["I2"]})       # wording no bank keyword covers
    s = DisclosureSession(bank, semantic_matcher=fake)
    (r,) = s.respond([question("Any allergies?")])
    assert r.path == "keyword" and fake.calls == []
    (r,) = s.respond([question("Zzz the microbe?")])
    assert r.path == "semantic" and rows_of(r) == ["I2"] and not r.needs_llm_fallback
    assert r.crosscheck["keyword_path"] == "unmatched" and r.crosscheck["agrees_with_keyword"] is False


def test_semantic_matcher_cannot_bypass_gates_or_invent_rows(bank):
    fake = FakeMatcher({"Resistance testing?": ["I7"], "Follow-up cornea?": ["M4", "NOPE"]})
    s = DisclosureSession(bank, semantic_matcher=fake)
    (r,) = s.respond([question("Resistance testing?")])
    assert r.disclosed == [] and r.withheld == [{"row": "I7", "reason": "requires_answered_rows:I2"}]
    (r,) = s.respond([question("Follow-up cornea?")])           # before any plan, M4 is not in the catalogue
    assert r.disclosed == [] and set(r.crosscheck["semantic_rejected"]) == {"M4", "NOPE"}


def test_catalogue_has_topics_not_answers(bank):
    s = DisclosureSession(bank)
    cat = s.catalogue(follow_up=False)
    ids = {c["id"] for c in cat}
    assert "H1" in ids and "M4" not in ids and not any(r.startswith("F") for r in ids)
    answers = {r.answer for r in bank.rows if r.documented}
    assert not any(c["topics"] in answers for c in cat) and all(set(c) <= {"id", "kind", "topics", "part_of"} for c in cat)


def test_semantic_first_routes_questions_and_crosschecks_actions(bank):
    fake = FakeMatcher({"Any allergies?": ["H8"], "Slit lamp examination": ["E2"], "What did they end up giving him?": ["_treatment_question"]})
    s = DisclosureSession(bank, semantic_matcher=fake, match_mode="semantic_first")
    (r,) = s.respond([question("Any allergies?")])
    assert r.path == "semantic" and r.crosscheck["agrees_with_keyword"] is True
    (r,) = s.respond([RequestItem(ref="ExMCaction:65", kind="action", text="Slit lamp examination", stage="initial_assessment")])
    assert r.path == "exact_action" and rows_of(r) == ["E2"] and r.crosscheck["agrees_with_exact"] is True
    (r,) = s.respond([question("What did they end up giving him?")])
    assert r.path == "treatment_question" and r.reply == bank.treatment_question_answer


def test_parse_matcher_reply():
    assert parse_matcher_reply('{"rows": ["H1", "X9"]}', {"H1"}) == (["H1"], ["X9"])
    assert parse_matcher_reply("Sure! ```json\n{\"rows\": []}\n```", {"H1"}) == ([], [])
    assert parse_matcher_reply("I think H1", {"H1"}) == ([], [])
    assert "Do not answer the request" in build_matcher_prompt("q", [{"id": "H1", "kind": "history", "topics": "injury"}])


def test_opening_presentation_question(session, bank):
    (r,) = session.respond([question("How old is he?")])
    assert r.path == "opening_presentation" and r.reply == bank.opening_presentation


def test_keyword_suffixes(session):
    (r,) = session.respond([question("Was the eye rinsed afterwards?")])
    assert rows_of(r) == ["H1b"]


# ---------------------------------------------------------------- calibration scoring

def test_calibration_scoring(bank):
    from cdss_bench.calibrate import score_item
    item = {"expected": ["E2", "E3"], "acceptable": ["E2e"]}
    assert score_item(item, {"E2", "E3", "E2e"}, bank)["exact"]
    s = score_item(item, {"E2", "H8"}, bank)
    assert s["missed"] == ["E3"] and s["documented_leaks"] == [] and s["leaks"] == ["H8"]   # H8 is undocumented
    s = score_item({"expected": ["E2c"]}, {"E2"}, bank)          # a chosen parent covers its documented components
    assert s["covered"] and s["leaks"] == ["E2"] and s["documented_leaks"] == ["E2"]
    s = score_item({"expected": ["_treatment_question"]}, {"_treatment_question"}, bank)
    assert s["exact"]


def test_calibration_labels_reference_real_rows(bank):
    import yaml
    spec = yaml.safe_load((BANK_PATH.parents[2] / "matcher_calibration/case_002_vibrio_shrimp.yaml").read_text())
    ids = [it["id"] for it in spec["items"]]
    assert len(ids) == len(set(ids)) == 105
    for it in spec["items"]:
        for rid in (it.get("expected") or []) + (it.get("acceptable") or []):
            assert rid.startswith("_") or bank.row(rid)


# ---------------------------------------------------------------- matcher failure handling and routing cache

def test_matcher_failure_stops_the_run_with_a_reason(bank):
    from cdss_bench.disclosure import MatcherError, RunInvalid

    def failing(text, catalogue):
        raise MatcherError("usage_limit_reached", "You've hit your limit · resets 3pm")

    s = DisclosureSession(bank, semantic_matcher=failing, match_mode="semantic_first")
    with pytest.raises(RunInvalid) as err:
        s.respond([action("ExMCaction:77", "initial_assessment"), question("Any allergies?")], request_id="ev-9")
    assert "usage limit reached" in str(err.value) and "resets 3pm" in str(err.value) and "Any allergies?" in str(err.value)
    assert s.disclosed_rows == []                          # nothing from the request was disclosed, not even the exact match
    assert s.invalid["reason"] == "usage_limit_reached" and s.log[-1]["event"] == "run_invalid"
    json.loads(s.log_jsonl().splitlines()[-1])
    with pytest.raises(RunInvalid):                        # the session refuses to continue
        s.respond([question("Any allergies?")])


def test_failure_classification_and_reply_validity():
    from cdss_bench.llm_matcher import classify_failure, reply_is_valid
    assert classify_failure(None, "Claude AI usage limit reached|1765300000") == "usage_limit_reached"
    assert classify_failure(429, "API Error: 429") == "rate_limited"
    assert classify_failure(400, "API Error: 400 Unsupported model: x") == "request_rejected"
    assert classify_failure(None, "timed out after 120 s") == "timed_out"
    assert classify_failure(529, "Overloaded") == "service_unavailable"
    assert reply_is_valid('{"rows": []}') and reply_is_valid('ok ```json\n{"rows": ["H1"]}```')
    assert not reply_is_valid("H1") and not reply_is_valid('{"row": "H1"}') and not reply_is_valid("")


def test_routing_cache_same_wording_same_rows(bank, tmp_path):
    from cdss_bench.disclosure import RoutingCache
    meta = {"bank": bank.sha256, "matcher": "fake"}
    fake = FakeMatcher({"Zzz the microbe?": ["I2"]})
    cache = RoutingCache(tmp_path / "routing.json", meta)
    s = DisclosureSession(bank, semantic_matcher=fake, routing_cache=cache)
    (r1,) = s.respond([question("Zzz the microbe?")])
    (r2,) = s.respond([question("  zzz the MICROBE ")])
    assert len(fake.calls) == 1 and rows_of(r1) == rows_of(r2) == ["I2"]
    assert r1.crosscheck["from_cache"] is False and r2.crosscheck["from_cache"] is True
    s.respond([question("Zzz the microbe?")], plan=PLAN_034, timepoint="day 2")     # different rows on offer: asked again
    assert len(fake.calls) == 2
    # a second run sharing the file reuses the routing; a changed bank or matcher is refused
    fake2 = FakeMatcher({})
    s2 = DisclosureSession(bank, semantic_matcher=fake2, routing_cache=RoutingCache(tmp_path / "routing.json", meta))
    (r3,) = s2.respond([question("Zzz the microbe?")])
    assert fake2.calls == [] and rows_of(r3) == ["I2"]
    with pytest.raises(ValueError):
        RoutingCache(tmp_path / "routing.json", {"bank": "other", "matcher": "fake"})


def test_cache_stores_rows_not_answers_so_gates_still_apply(bank):
    from cdss_bench.disclosure import RoutingCache
    fake = FakeMatcher({"Resistance testing?": ["I7"]})
    s = DisclosureSession(bank, semantic_matcher=fake, routing_cache=RoutingCache())
    (r,) = s.respond([question("Resistance testing?")])
    assert r.disclosed == []                                # culture not yet disclosed
    s.respond([action("ExMCaction:39", "investigation")])
    (r,) = s.respond([question("Resistance testing?")])
    assert rows_of(r) == ["I7"] and len(fake.calls) == 1    # same routing from the cache, different answer


def test_prerequisites_in_the_same_request_do_not_depend_on_order(bank):
    culture, susceptibility = action("ExMCaction:39", "investigation"), action("ExMCaction:94", "investigation")
    for items in ([culture, susceptibility], [susceptibility, culture]):
        results = DisclosureSession(bank).respond(items)
        assert sorted(r for res in results for r in rows_of(res)) == ["I2", "I7"]
    fake = FakeMatcher({"Culture and sensitivities?": ["I7", "I5", "I2"]})            # rows returned prerequisite-last
    (r,) = DisclosureSession(bank, semantic_matcher=fake, match_mode="semantic_first").respond([question("Culture and sensitivities?")])
    assert sorted(rows_of(r)) == ["I2", "I5", "I7"] and r.withheld == []
    (r,) = DisclosureSession(bank).respond([susceptibility])                           # alone, it is still withheld
    assert r.disclosed == [] and r.withheld == [{"row": "I7", "reason": "requires_answered_rows:I2"}]


def test_unlisted_action_is_routed_by_its_name(bank):
    fake = FakeMatcher({"Microscopy": ["I4"], "Orbital CT": []})
    s = DisclosureSession(bank, semantic_matcher=fake, match_mode="semantic_first")
    (r,) = s.respond([RequestItem(ref="ExMCaction:47", kind="action", text="Microscopy", stage="investigation")])
    assert r.path == "action_by_name" and rows_of(r) == ["I4"] and r.crosscheck["routed_by_name"] is True
    (r,) = s.respond([RequestItem(ref="ExMCaction:999", kind="action", text="Orbital CT", stage="investigation")])
    assert r.path == "unmatched" and r.reply == bank.default_answer             # not documented stays not documented
    # a listed id is still decided by the exact rows, never by the name
    (r,) = s.respond([RequestItem(ref="ExMCaction:65", kind="action", text="Microscopy", stage="initial_assessment")])
    assert r.path == "exact_action" and rows_of(r) == ["E2"] and r.crosscheck["agrees_with_exact"] is False
    # the disclosure rules still apply to a name-routed action
    gated = DisclosureSession(bank, semantic_matcher=FakeMatcher({"Antibiogram": ["I7"]}), match_mode="semantic_first")
    (r,) = gated.respond([RequestItem(ref="ExMCaction:998", kind="action", text="Antibiogram", stage="investigation")])
    assert r.disclosed == [] and r.withheld == [{"row": "I7", "reason": "requires_answered_rows:I2"}]
    # without a semantic matcher the name is matched on keywords
    (r,) = DisclosureSession(bank).respond([RequestItem(ref="CUAction:018", kind="action", text="Fluorescein staining")])
    assert r.path == "action_by_name" and rows_of(r) == ["E7"]


def test_free_text_answers_close_and_follow_bank_order(bank):
    from cdss_bench.disclosure import CLOSING
    fake = FakeMatcher({"Smear, culture and sensitivities?": ["I7", "I4", "I2"], "Any hypopyon, and is the infiltrate better?": ["M4a"]})
    s = DisclosureSession(bank, semantic_matcher=fake, match_mode="semantic_first")
    (r,) = s.respond([question("Smear, culture and sensitivities?")])
    order = [r.reply.index(bank.row(i).answer) for i in ("I2", "I4", "I7")]        # bank order, not the matcher's
    assert order == sorted(order) and r.reply.endswith(CLOSING)
    (r,) = s.respond([question("Any hypopyon, and is the infiltrate better?")], plan=PLAN_034, timepoint="1 week")
    assert r.reply == "Corneal infiltrate improved. (about one week) " + CLOSING           # the hypopyon part is not dropped silently
    (r,) = s.respond([action("ExMCaction:77", "initial_assessment")])
    assert r.reply == bank.row("E1").answer                                               # an exact single request carries no closing
    (r,) = s.respond([question("Zzz qqq?")])
    assert r.reply == bank.default_answer


def test_split_rows_give_one_finding_each(session, bank):
    (r,) = session.respond([question("Is there photophobia?")])
    assert rows_of(r) == ["H3e"] and "Tearing" not in r.reply
    (r,) = session.respond([question("Any other symptoms?")])
    assert rows_of(r) == ["H3"]
    (r,) = session.respond([question("Has the epithelial defect healed?")], plan=PLAN_034, timepoint="1 week")
    assert rows_of(r) == ["M4c"] and "infiltrate" not in r.reply
    (r,) = session.respond([action("ExMCaction:65", "monitoring")], plan=PLAN_034, timepoint="1 week")
    assert rows_of(r) == ["M4"]                                                           # the whole follow-up examination


def test_follow_up_row_without_a_stated_time(bank):
    import dataclasses
    from cdss_bench.disclosure import timepoint_matches
    assert timepoint_matches("day 3", "not stated") and timepoint_matches("2 months", None)
    assert not timepoint_matches("initial visit", "not stated") and not timepoint_matches(None, "not stated")
    rows = [dataclasses.replace(r, timepoint="not stated") if r.id == "M5" else r for r in bank.rows]
    s = DisclosureSession(dataclasses.replace(bank, rows=rows))
    (r,) = s.respond([question("Any complications?")], plan=PLAN_034, timepoint="day 4")
    assert rows_of(r) == ["M5"] and "(time not stated in the case)" in r.reply
    bad = [dataclasses.replace(r, timepoint="soonish") if r.id == "M5" else r for r in bank.rows]
    with pytest.raises(ValueError):
        DisclosureSession(dataclasses.replace(bank, rows=bad))


def test_period_statements_are_not_released_early(bank):
    s = DisclosureSession(bank)
    (r,) = s.respond([question("Any complications?")], plan=PLAN_034, timepoint="day 2")
    assert r.disclosed == [] and r.reply == bank.default_answer            # "through about two weeks" is not known at day 2
    (r,) = s.respond([question("Any complications?")], plan=PLAN_034, timepoint="2 weeks")
    assert rows_of(r) == ["M5"]


def test_presenting_symptoms_are_labelled_in_follow_up_answers(session, bank):
    from cdss_bench.disclosure import CLOSING
    (r,) = session.respond([question("Is there photophobia?")], plan=PLAN_034, timepoint="day 3")
    assert r.reply == "At the initial visit: Photophobia is present. " + CLOSING
    (r,) = session.respond([question("Is there photophobia?")])
    assert r.reply == "Photophobia is present. " + CLOSING
