"""Request matching and disclosure for interactive benchmark runs.

The model under test asks for information; this module decides which answer-bank rows answer each request item and
whether each row may be disclosed now. It never writes answer text: disclosed text is the row's `answer`, verbatim.

Matching paths, in order (recorded on every result):
  exact_action   - a KG action id matched a row's action_refs
  action_by_name - no row lists the requested KG action id, so the action's name was routed like a free-text question
  exact_intake   - a structured intake field matched a row's intake_fields
  keyword        - free text matched a row keyword (word-boundary, case-insensitive)
  treatment_question - free text asked what treatment was given or how the case turned out
  opening_presentation - free text asked something the opening sentence already states (age, sex, affected eye)
  unmatched      - nothing matched; the caller may try a constrained LLM fallback, otherwise the default answer is sent
Disclosure rules (from the answer bank): requires_answered_rows, monitoring_gate.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import threading
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Callable, Iterable, Optional

from .answer_bank import AnswerBank, Row

TREATMENT_QUESTION_PATTERNS = (
    r"\bwhat (treatment|medication|drug|antibiotic)s? (was|were|did)\b", r"\bwhat was (he|she|the patient) (given|treated with|started on)\b",
    r"\bhow did (he|she|the patient|it|the case) (do|turn out|respond)\b", r"\b(final|eventual) outcome\b",
    r"\bwhat happened (next|after)\b", r"\bwas (he|she) (treated|started)\b", r"\bdid (it|the ulcer|the eye) heal\b",
)
# Questions the opening presentation already answers (age, sex, affected eye): the opening sentence is re-sent verbatim.
OPENING_PRESENTATION_PATTERNS = (
    r"\bhow old\b", r"\b(his|her|the patient'?s?) age\b", r"\bage of the patient\b", r"\bwhat (sex|gender)\b",
    r"\bwhich eye\b", r"\blaterality\b", r"\bpresenting complaint\b", r"\bchief complaint\b",
)
_NUMBER_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
                 "a": 1, "an": 1}


# ------------------------------------------------------------------ timepoints

def _num(tok: str) -> Optional[float]:
    tok = tok.lower()
    if tok in _NUMBER_WORDS:
        return float(_NUMBER_WORDS[tok])
    try:
        return float(tok)
    except ValueError:
        return None


def timepoint_range(text: Optional[str]) -> Optional[tuple[float, float]]:
    """Parse a timepoint into an inclusive day range, counted from the initial visit (day 0). 'about' widens by roughly
    30%; 'after' opens the upper end. 'through X' is read as X: a statement about a whole period is known only at its end,
    so it must not be released earlier. Returns None when the text names no recognisable time."""
    if not text:
        return None
    t = text.lower().strip()
    days = None
    m = re.search(r"\bday\s+(\w+)", t)
    if m and _num(m.group(1)) is not None:
        days = _num(m.group(1))
    m = re.search(r"\bweek\s+(\w+)", t)
    if days is None and m and _num(m.group(1)) is not None:
        days = _num(m.group(1)) * 7
    m = re.search(r"\b(\w+)[\s-]+(day|days|week|weeks|month|months|hour|hours)\b", t)
    if days is None and m and _num(m.group(1)) is not None:
        unit = m.group(2)
        n = _num(m.group(1))
        days = n * (7 if unit.startswith("week") else 30 if unit.startswith("month") else 1 / 24 if unit.startswith("hour") else 1)
    if days is None and re.search(r"\b(a|one) week\b", t):
        days = 7.0
    if days is None:
        if re.search(r"\b(initial visit|initial|presentation|first visit|baseline|today|now|same day|same visit)\b", t):
            return (0.0, 0.0)
        return None
    if t.startswith("after"):
        return (days + 1, float("inf"))
    if "about" in t or "approximately" in t or "around" in t:
        spread = max(1.0, round(days * 0.3))
        return (days - spread, days + spread)
    return (days, days)


TIME_NOT_STATED = "not stated"       # a follow-up row whose time the source does not give: `timepoint: not stated`
CLOSING = "Anything else asked in this item is not documented in this case."


def time_not_stated(row_timepoint: Optional[str]) -> bool:
    return not row_timepoint or TIME_NOT_STATED in row_timepoint.lower()


def timepoint_matches(requested: Optional[str], row_timepoint: Optional[str]) -> bool:
    """A follow-up row is disclosed only for a request whose timepoint falls inside the row's range. When the source
    gives no time for a follow-up finding, any request that names a later time matches it; a time is never invented."""
    req = timepoint_range(requested)
    if req is None:
        return False
    if time_not_stated(row_timepoint):
        return req[1] > 0
    row = timepoint_range(row_timepoint)
    if row is None:
        return False
    point = (req[0] + req[1]) / 2 if req[1] != float("inf") else req[0]
    return row[0] <= point <= row[1]


def request_phase(has_treatment_plan: bool, timepoint: Optional[str]) -> str:
    """Which visit a request is about. `follow_up` only when a committed plan recommends treatment AND the request names
    a time after the initial visit; otherwise `initial`.
    Follow-up means reassessment after treatment, so until a plan recommends a treatment the model is still working up
    the initial visit, whatever time it names: a plan that defers treatment pending the examination must not make the
    first examination unreachable. Initial-visit findings also stay available after a treatment plan for a request
    that names no later time, and follow-up findings are never given for such a request."""
    rng = timepoint_range(timepoint)
    return "follow_up" if has_treatment_plan and rng is not None and rng[1] > 0 else "initial"


# ------------------------------------------------------------------ request items

@dataclass
class RequestItem:
    ref: str                 # KG action id, "question:<n>", "intake:<field>", or "text:<n>" for the baseline arm
    kind: str                # action | intake_field | question
    text: str = ""
    stage: Optional[str] = None


@dataclass
class PlanState:
    has_plan: bool = False
    treatment_classes: tuple[str, ...] = ()


@dataclass
class ItemResult:
    item: dict
    path: str
    matched_rows: list[str]
    disclosed: list[dict]               # {row, answer, timepoint}
    withheld: list[dict]                # {row, reason}
    reply: str                          # the exact text sent back to the model for this item
    crosscheck: dict = field(default_factory=dict)   # the other matcher's opinion (semantic vs keyword / exact id)
    needs_llm_fallback: bool = False


def _keyword_hit(text: str, keyword: str) -> bool:
    """Whole-word match, allowing a plural or past-tense ending ('contact lens' matches 'contact lenses', 'rinse' matches
    'rinsed'; 'work' never matches 'workup')."""
    return re.search(r"(?<![a-z0-9])" + re.escape(keyword) + r"(?:e?s|e?d)?(?![a-z0-9])", text) is not None


def classes_from_text(text: str, bank: AnswerBank) -> tuple[str, ...]:
    """Baseline arm only: map plain-text treatment wording onto KG action classes using the bank's mapping."""
    mapping = bank.monitoring_rule.get("baseline_arm_class_mapping") or {}
    low = (text or "").lower()
    return tuple(cls for cls, phrases in mapping.items() if any(_keyword_hit(low, p.lower()) for p in phrases))


# ------------------------------------------------------------------ semantic matcher (LLM) interface
# A semantic matcher receives the request text and a catalogue of eligible rows (id, kind, topics; never answer text)
# and returns row ids. Code then validates the ids and applies every disclosure rule, so the LLM cannot invent or unlock
# an answer: it can only point at rows.
SemanticMatcher = Callable[[str, list[dict]], list[str]]
TREATMENT_PSEUDO_ROW = "_treatment_question"
OPENING_PSEUDO_ROW = "_opening_presentation"
MATCH_MODES = ("keyword_first", "semantic_first")


class MatcherError(RuntimeError):
    """The semantic matcher could not produce a usable routing (usage limit, timeout, malformed reply...).
    `reason` is a short code; `detail` is the matcher's own message, verbatim."""

    def __init__(self, reason: str, detail: str = "") -> None:
        super().__init__(f"{reason}: {detail}" if detail else reason)
        self.reason, self.detail = reason, detail


class RunInvalid(RuntimeError):
    """Raised by DisclosureSession.respond when a request cannot be answered reliably. The run must stop: nothing was
    sent for the failed request, and the run is recorded as invalid rather than scored."""


class RoutingCache:
    """Remembers which rows the semantic matcher chose for a question, so identical wording is always routed the same way.

    It stores row ids only. Disclosure rules are re-applied on every request, so the same question can still get a
    different answer later in a run (for example once the culture result has been disclosed).
    The key covers the normalised question text and the set of rows on offer (which differs before and after a plan).
    With a `path` the cache is shared by every run that uses the file; `meta` (answer-bank hash, matcher model, effort,
    prompt hash) must match what the file was created with, so a changed bank or matcher can never reuse old routings.
    """

    def __init__(self, path: Optional[str | Path] = None, meta: Optional[dict] = None) -> None:
        self.path = Path(path) if path else None
        self.meta = dict(meta or {})
        self.entries: dict[str, dict] = {}
        self._lock = threading.Lock()
        if self.path and self.path.exists():
            data = json.loads(self.path.read_text())
            if data.get("meta") != self.meta:
                raise ValueError(f"routing cache {self.path} was built with {data.get('meta')}, not {self.meta}; "
                                 "use a new cache file for a changed answer bank or matcher")
            self.entries = data.get("entries", {})

    @staticmethod
    def normalize(text: str) -> str:
        return re.sub(r"\s+", " ", (text or "").lower()).strip(" ?.!:;,")

    def key(self, text: str, catalogue: list[dict]) -> str:
        offered = ",".join(sorted(c["id"] for c in catalogue))
        return hashlib.sha256(f"{self.normalize(text)}|{offered}".encode()).hexdigest()[:24]

    def get(self, text: str, catalogue: list[dict]) -> Optional[list[str]]:
        entry = self.entries.get(self.key(text, catalogue))
        return list(entry["ids"]) if entry else None

    def put(self, text: str, catalogue: list[dict], ids: list[str]) -> None:
        with self._lock:
            self.entries[self.key(text, catalogue)] = {"text": self.normalize(text), "ids": list(ids)}
            if self.path:
                tmp = self.path.with_suffix(self.path.suffix + ".tmp")
                tmp.write_text(json.dumps({"meta": self.meta, "entries": self.entries}, indent=1, sort_keys=True))
                os.replace(tmp, self.path)


def build_matcher_prompt(text: str, catalogue: list[dict]) -> str:
    """Prompt for a constrained LLM matcher. The reply must be JSON: {"rows": ["H1", ...]} (empty list if nothing fits)."""
    lines = [f'{c["id"]} [{c["kind"]}{", part of " + c["part_of"] if c.get("part_of") else ""}]: {c["topics"]}' for c in catalogue]
    return ("You route a clinician's information request to rows of a case answer bank. Return the ids of every row whose "
            "topic the request asks about, and no others; a request with several parts may need several rows. If it asks "
            "for a whole examination, choose that examination's row; choose a 'part of' row only for a specific finding. "
            f"Choose {TREATMENT_PSEUDO_ROW} only if it asks what treatment the patient actually received or how the case "
            f"turned out; choose {OPENING_PSEUDO_ROW} only if it asks the age, sex, affected eye or presenting complaint. "
            "Do not answer the request. Reply with JSON only, for example "
            '{"rows": ["H1", "E2"]}, or {"rows": []} if no row fits.\n\nRows:\n' + "\n".join(lines) +
            f"\n\nRequest: {text}\n")


def parse_matcher_reply(reply: str, allowed_ids: Iterable[str]) -> tuple[list[str], list[str]]:
    """Return (accepted ids, rejected ids). Anything that is not valid JSON with a `rows` list is treated as no match."""
    allowed = set(allowed_ids)
    m = re.search(r"\{.*\}", reply or "", re.S)
    try:
        ids = json.loads(m.group(0)).get("rows", []) if m else []
    except (json.JSONDecodeError, AttributeError):
        ids = []
    ids = [str(i) for i in ids] if isinstance(ids, list) else []
    return [i for i in ids if i in allowed], [i for i in ids if i not in allowed]


class DisclosureSession:
    """One run's disclosure state: which rows have been disclosed, and a log of every request and reply.

    match_mode:
      keyword_first  - deterministic paths first; the semantic matcher (if any) sees only unmatched questions
      semantic_first - the semantic matcher routes every free-text question; keyword hits are logged as a cross-check.
                       Exact action and intake matches still decide those items, and the semantic matcher is also run on
                       action names so its agreement with exact ids can be reported as a simulator accuracy estimate.
    """

    def __init__(self, bank: AnswerBank, intake_aliases: Optional[dict[str, str]] = None,
                 semantic_matcher: Optional[SemanticMatcher] = None, match_mode: str = "keyword_first",
                 routing_cache: Optional[RoutingCache] = None) -> None:
        if match_mode not in MATCH_MODES:
            raise ValueError(f"match_mode must be one of {MATCH_MODES}")
        self.bank = bank
        self.intake_aliases = dict(intake_aliases or {})   # e.g. config/intake_schema.yaml `aliases`
        self.semantic_matcher = semantic_matcher
        self.match_mode = match_mode
        self.routing_cache = routing_cache
        self._order = {r.id: n for n, r in enumerate(bank.rows)}
        for r in bank.rows:           # a mistyped follow-up time must fail loudly, not silently become unreachable
            if r.condition.get("monitoring_gate") and not time_not_stated(r.timepoint) and timepoint_range(r.timepoint) is None:
                raise ValueError(f"row {r.id}: follow-up timepoint {r.timepoint!r} cannot be read; give a time or '{TIME_NOT_STATED}'")
        self.invalid: Optional[dict] = None                # set when the run had to stop; see RunInvalid
        self.disclosed_rows: list[str] = []
        self.log: list[dict] = []

    def catalogue(self, follow_up: bool) -> list[dict]:
        """Rows the semantic matcher may choose from at this point: eligible, topic-described, no answer text."""
        cat = [{"id": r.id, "kind": r.kind, "topics": ", ".join(r.keywords), "part_of": r.parent_id} for r in self.bank.rows
               if r.keywords and r.kind != "intake_field" and self._eligible(r, follow_up)]
        cat.append({"id": TREATMENT_PSEUDO_ROW, "kind": "protocol", "topics": "what treatment the patient actually received, or how the case turned out"})
        cat.append({"id": OPENING_PSEUDO_ROW, "kind": "protocol", "topics": "age, sex, affected eye, presenting complaint"})
        return cat

    def _semantic(self, text: str, follow_up: bool) -> tuple[list[str], list[str], bool]:
        """Return (accepted ids, rejected ids, served_from_cache). Raises MatcherError if the matcher fails."""
        cat = self.catalogue(follow_up)
        raw = self.routing_cache.get(text, cat) if self.routing_cache else None
        cached = raw is not None
        if raw is None:
            raw = list(self.semantic_matcher(text, cat)) if self.semantic_matcher else []
            if self.routing_cache and self.semantic_matcher:
                self.routing_cache.put(text, cat, raw)
        allowed = {c["id"] for c in cat}
        return [i for i in raw if i in allowed], [i for i in raw if i not in allowed], cached

    @staticmethod
    def _suppress_components(hits: list[Row]) -> list[Row]:
        # a matched parent row (E2) already contains its documented components; keep only undocumented components
        parents = {r.id for r in hits}
        return [r for r in hits if not (r.parent_id in parents and r.documented)]

    # -------------------------------------------------------------- matching
    @staticmethod
    def _eligible(row: Row, follow_up: bool) -> bool:
        if row.kind == "monitoring":
            return follow_up                  # follow-up rows answer only a follow-up request
        if row.kind == "exam":
            return not follow_up              # a follow-up exam request is never answered with initial-visit findings
        return True                           # history, intake and investigation rows stay answerable in either phase

    def _keyword_path(self, text: str, follow_up: bool) -> tuple[str, list[Row]]:
        low = (text or "").lower()
        if any(re.search(p, low) for p in TREATMENT_QUESTION_PATTERNS):
            return "treatment_question", []
        if any(re.search(p, low) for p in OPENING_PRESENTATION_PATTERNS):
            return "opening_presentation", []
        hits = [r for r in self.bank.rows
                if r.keywords and any(_keyword_hit(low, k) for k in r.keywords) and self._eligible(r, follow_up)]
        hits = self._suppress_components(hits)
        return ("keyword", hits) if hits else ("unmatched", [])

    def _from_ids(self, ids: list[str]) -> tuple[str, list[Row]]:
        if TREATMENT_PSEUDO_ROW in ids:
            return "treatment_question", []
        rows = self._suppress_components([self.bank.row(i) for i in ids if not i.startswith("_")])
        if rows:
            return "semantic", rows
        if OPENING_PSEUDO_ROW in ids:
            return "opening_presentation", []
        return "unmatched", []

    def _route_text(self, text: str, follow_up: bool) -> tuple[str, list[Row], dict]:
        """Route free text: keywords, the semantic matcher, or both, depending on the match mode."""
        kw_path, kw_rows = self._keyword_path(text, follow_up)
        if not self.semantic_matcher or (self.match_mode == "keyword_first" and kw_path != "unmatched"):
            return kw_path, kw_rows, {}
        sem, rejected, cached = self._semantic(text, follow_up)
        path, sem_rows = self._from_ids(sem)

        def outcome(p: str, rs: list[Row]) -> tuple:     # 'keyword' and 'semantic' are both "these rows"
            return ("rows" if p in ("keyword", "semantic") else p, frozenset(r.id for r in rs))
        check = {"keyword_path": kw_path, "keyword_rows": [r.id for r in kw_rows], "semantic_ids": sem, "semantic_rejected": rejected,
                 "from_cache": cached, "agrees_with_keyword": outcome(kw_path, kw_rows) == outcome(path, sem_rows)}
        return path, sem_rows, check

    def match(self, item: RequestItem, follow_up: bool) -> tuple[str, list[Row], dict]:
        """Return (path, rows, crosscheck). `follow_up` is the request's phase (see request_phase); crosscheck records
        what the other matcher said, for the simulator log."""
        rows = self.bank.rows
        if item.kind == "action":
            listed = [r for r in rows if item.ref in r.action_refs]
            hits = [r for r in listed if self._eligible(r, follow_up)]
            if hits or listed:
                # The bank lists this action id: the exact rows decide. The semantic matcher also routes the action's
                # name, only so that its agreement with the exact answer can be reported.
                check: dict = {}
                if self.semantic_matcher and self.match_mode == "semantic_first" and item.text:
                    sem, rejected, cached = self._semantic(item.text, follow_up)
                    check = {"semantic_rows": sem, "semantic_rejected": rejected, "from_cache": cached,
                             "agrees_with_exact": set(sem) == {r.id for r in self._suppress_components(hits)}}
                return ("exact_action", hits, check) if hits else ("unmatched", [], check)
            # No row lists this action id. The same request is looked up by the action's name, exactly as a free-text
            # question would be, so the bank does not have to list every id a model might request.
            if not item.text:
                return "unmatched", [], {}
            path, named, check = self._route_text(item.text, follow_up)
            check["routed_by_name"] = True
            return ("action_by_name", named, check) if path in ("keyword", "semantic") else ("unmatched", [], check)
        if item.kind == "intake_field":
            field_name = item.ref.split(":", 1)[-1]
            field_name = self.intake_aliases.get(field_name, field_name)
            hits = [r for r in rows if field_name in r.intake_fields]
            return ("exact_intake", hits, {}) if hits else ("unmatched", [], {})
        return self._route_text(item.text, follow_up)

    # -------------------------------------------------------------- disclosure rules
    def _withhold_reason(self, row: Row, plan: PlanState, timepoint: Optional[str],
                         available: Optional[set] = None) -> Optional[str]:
        needs = row.condition.get("requires_answered_rows") or []
        available = self.disclosed_rows if available is None else available
        missing = [r for r in needs if r not in available]
        if missing:
            return f"requires_answered_rows:{','.join(missing)}"
        if row.condition.get("monitoring_gate"):
            if not plan.has_plan:
                return "monitoring_gate:no_committed_plan"
            eligible = set(self.bank.monitoring_rule.get("eligible_action_classes") or [])
            if eligible and not (eligible & set(plan.treatment_classes)):
                return "monitoring_gate:treatment_class_not_eligible"
            if not timepoint_matches(timepoint, row.timepoint):
                return "monitoring_gate:timepoint_mismatch"
        return None

    def respond(self, items: Iterable[RequestItem], plan: Optional[PlanState] = None, timepoint: Optional[str] = None,
                request_id: Optional[str] = None) -> list[ItemResult]:
        if self.invalid:
            raise RunInvalid(self.invalid["message"])
        plan = plan or PlanState()
        items = list(items)
        phase = request_phase(plan.has_plan and bool(plan.treatment_classes), timepoint)
        follow_up = phase == "follow_up"
        later = (timepoint_range(timepoint) or (0, 0))[1] > 0
        # Route every item before disclosing anything, so a matcher failure never leaves a request half answered.
        routed = []
        for item in items:
            try:
                routed.append(self.match(item, follow_up))
            except MatcherError as exc:
                label = item.text or item.ref
                message = (f"Run stopped and marked invalid. The matcher failed on the request item \"{label}\": "
                           f"{exc.reason.replace('_', ' ')}" + (f" (matcher said: {exc.detail})" if exc.detail else "") +
                           ". Nothing was sent to the model for this request, so no answer was wrongly withheld. "
                           "Discard this run and start it again once the cause is resolved.")
                self.invalid = {"event": "run_invalid", "reason": exc.reason, "detail": exc.detail, "message": message,
                                "request_id": request_id, "failed_item": asdict(item), "items_in_request": len(items)}
                self.log.append(dict(self.invalid))
                raise RunInvalid(message) from exc
        # A prerequisite counts when it was disclosed earlier OR is being disclosed in this same request, whatever the
        # order of items and rows: asking for a culture and its susceptibilities together releases both, asking for
        # susceptibilities alone releases nothing.
        available = set(self.disclosed_rows)
        candidates = {row.id: row for _, rows, _ in routed for row in rows}
        grew = True
        while grew:
            grew = False
            for row in candidates.values():
                if row.id not in available and self._withhold_reason(row, plan, timepoint, available) is None:
                    available.add(row.id)
                    grew = True
        results: list[ItemResult] = []
        for item, (path, rows, crosscheck) in zip(items, routed):
            disclosed, withheld = [], []
            if path == "treatment_question":
                reply = self.bank.treatment_question_answer
            elif path == "opening_presentation":
                reply = self.bank.opening_presentation
            else:
                for row in rows:
                    reason = self._withhold_reason(row, plan, timepoint, available)
                    if reason:
                        withheld.append({"row": row.id, "reason": reason})
                    else:
                        disclosed.append({"row": row.id, "answer": row.answer, "timepoint": row.timepoint})
                        if row.id not in self.disclosed_rows:
                            self.disclosed_rows.append(row.id)
                reply = self._compose(disclosed, label_initial=plan.has_plan or later, free_text=item.kind == "question", follow_up=follow_up)
            res = ItemResult(item=asdict(item), path=path, matched_rows=[r.id for r in rows], disclosed=disclosed,
                             withheld=withheld, reply=reply, crosscheck=crosscheck,
                             needs_llm_fallback=(path == "unmatched" and item.kind == "question" and self.semantic_matcher is None))
            results.append(res)
            self.log.append({"request_id": request_id, "timepoint": timepoint, "phase": phase, "plan": asdict(plan), **asdict(res)})
        return results

    def _compose(self, disclosed: list[dict], label_initial: bool, free_text: bool = False, follow_up: bool = False) -> str:
        """One item's reply from the rows disclosed for it. Row answers are used word for word, in the answer bank's own
        order (the order the source reports them), never the matcher's. A time label is added only where the source gives
        one. Initial-visit examination findings are labelled when the request came after a plan or named a later time, so
        they are never mistaken for follow-up findings. A free-text answer that contains a documented finding ends with a
        closing sentence, so a part of the question that matched no row is not dropped silently."""
        default = self.bank.default_answer
        parts, bare_default, any_documented = [], False, False
        for d in sorted(disclosed, key=lambda d: self._order[d["row"]]):
            row = self.bank.row(d["row"])
            if row.answer == default:
                bare_default = True
                continue
            label = "time not stated in the case" if row.kind == "monitoring" and time_not_stated(row.timepoint) else row.timepoint
            text = row.answer + (f" ({label})" if label else "")
            # History rows describe the presentation. In a follow-up answer they are labelled too, so that a symptom
            # recorded at the first visit is never read as still present at the time asked about.
            if (row.kind == "exam" and label_initial) or (row.kind == "history" and follow_up):
                text = "At the initial visit: " + text
            any_documented = any_documented or row.documented
            if text not in parts:
                parts.append(text)
        if not parts:
            return default
        if bare_default or (free_text and any_documented):
            parts.append(CLOSING)
        return " ".join(parts)

    @staticmethod
    def render(results: list[ItemResult]) -> str:
        """The single message sent back to the model: one line per requested item, nothing else."""
        lines = []
        for r in results:
            label = r.item.get("text") or r.item.get("ref")
            lines.append(f"- {label}: {r.reply}")
        return "\n".join(lines)

    def log_jsonl(self) -> str:
        return "\n".join(json.dumps(e, sort_keys=True) for e in self.log)
