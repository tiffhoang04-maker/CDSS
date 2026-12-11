"""Load a case answer bank (benchmark/references/<case>/answer_bank.yaml)."""
from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

import yaml


@dataclass(frozen=True)
class Row:
    id: str
    stage: str
    kind: str                       # history | intake_field | exam | investigation | monitoring
    answer: str
    documented: bool
    keywords: tuple[str, ...] = ()
    action_refs: tuple[str, ...] = ()
    intake_fields: tuple[str, ...] = ()
    timepoint: Optional[str] = None
    condition: dict = field(default_factory=dict)
    source_ref: Optional[str] = None

    @property
    def parent_id(self) -> Optional[str]:
        """Component rows (E2a, E2b...) belong to their parent (E2): an id ending in one lowercase letter after a digit."""
        if len(self.id) > 1 and self.id[-1].islower() and self.id[-2].isdigit():
            return self.id[:-1]
        return None


@dataclass
class AnswerBank:
    case_id: str
    role: str
    status: str
    opening_presentation: str
    default_answer: str
    treatment_question_answer: str
    rows: list[Row]
    disclosure_rules: dict
    sha256: str

    @staticmethod
    def from_yaml(path: str | Path) -> "AnswerBank":
        raw_bytes = Path(path).read_bytes()
        data = yaml.safe_load(raw_bytes) or {}
        rows = []
        for r in data.get("rows", []):
            m = r.get("match") or {}
            rows.append(Row(
                id=r["id"], stage=r["stage"], kind=r["kind"], answer=r["answer"], documented=bool(r.get("documented", False)),
                keywords=tuple(k.lower() for k in m.get("keywords", []) or []),
                action_refs=tuple(m.get("action_refs", []) or []),
                intake_fields=tuple(m.get("intake_fields", []) or []),
                timepoint=r.get("timepoint"), condition=dict(r.get("condition") or {}), source_ref=r.get("source_ref")))
        ids = [r.id for r in rows]
        if len(ids) != len(set(ids)):
            raise ValueError(f"duplicate row ids in {path}")
        return AnswerBank(
            case_id=data["case_id"], role=data.get("role", "development"), status=data.get("status", "draft"),
            opening_presentation=data["opening_presentation"], default_answer=data["default_answer"],
            treatment_question_answer=data["treatment_question_answer"], rows=rows,
            disclosure_rules=dict(data.get("disclosure_rules") or {}), sha256=hashlib.sha256(raw_bytes).hexdigest())

    def row(self, row_id: str) -> Row:
        for r in self.rows:
            if r.id == row_id:
                return r
        raise KeyError(row_id)

    @property
    def monitoring_rule(self) -> dict[str, Any]:
        return dict(self.disclosure_rules.get("monitoring_gate") or {})
