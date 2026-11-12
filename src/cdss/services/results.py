"""Result-schema registry (config/result_schemas.yaml): verbatim-first validation."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

import yaml


@dataclass
class ValidationOutcome:
    ok: bool
    reasons: list[str] = field(default_factory=list)
    family: Optional[str] = None
    result_schema: dict[str, Any] = field(default_factory=dict)


class ResultSchemaRegistry:
    def __init__(self, data: dict) -> None:
        self.status = data.get("status", "draft")
        self.default = data.get("default", {})
        self.families: dict[str, dict] = data.get("families", {})
        self._by_action: dict[str, str] = {}
        for fam, spec in self.families.items():
            for a in spec.get("actions", []):
                self._by_action[a] = fam
        self.stage_overrides: dict[str, str] = dict(data.get("workflow_stage_overrides") or {})

    @staticmethod
    def from_yaml(path: Path) -> "ResultSchemaRegistry":
        return ResultSchemaRegistry(yaml.safe_load(Path(path).read_text()) or {})

    def stage_for(self, action_ref: str, has_plan: bool) -> str:
        """Workflow stage a requested action belongs to, from its result family (config). Examination families are initial assessment
        before the first plan and monitoring after it; diagnostic families are investigation; therapies are treatment planning.
        Unconfigured actions default to investigation."""
        override = self.stage_overrides.get(action_ref)
        if override:
            return override
        fam = self._by_action.get(action_ref)
        stage = (self.families.get(fam) or {}).get("workflow_stage", "investigation") if fam else "investigation"
        if stage == "examination":
            return "monitoring" if has_plan else "initial_assessment"
        return stage

    def actions_hinted_by_text(self, text: str) -> list[str]:
        """Action refs whose family text_hints appear in the text. Advisory only; never used for validation."""
        low = (text or "").lower()
        out: list[str] = []
        for fam, spec in self.families.items():
            if any(h and h.lower() in low for h in spec.get("text_hints", [])):
                out.extend(a for a in spec.get("actions", []) if a not in out)
        return out

    def family_for(self, action_ref: str) -> tuple[Optional[str], dict]:
        fam = self._by_action.get(action_ref)
        return fam, (self.families.get(fam, {}) if fam else {})

    def schema_for(self, action_ref: str, kg_props: Optional[dict] = None) -> dict[str, Any]:
        fam, spec = self.family_for(action_ref)
        kg_props = kg_props or {}
        kg_contract = {k: kg_props.get(k) for k in ("output_type", "output_params", "normal_range", "output_format")
                       if kg_props.get(k) is not None}
        return {
            "family": fam,
            "source": "config" if fam else ("kg" if kg_contract else "none"),
            "verbatim_result": "always preserved as given; required when documentation_status=result_recorded",
            "structured_fields": spec.get("structured_fields", []),
            "result_values_allowed": spec.get("result_values_allowed", True),
            "kg_contract": kg_contract or None,
            "kg_contract_policy": self.default.get("kg_output_params_policy", "offer_as_optional_mapped_value"),
            "documentation_statuses": ["no_result", "result_recorded", "inconclusive", "pending"],
        }

    def validate(self, action_ref: str, payload: dict, kg_props: Optional[dict] = None) -> ValidationOutcome:
        fam, spec = self.family_for(action_ref)
        reasons: list[str] = []
        status = payload.get("documentation_status")
        verbatim = payload.get("verbatim_result")
        structured = payload.get("structured") or {}
        mapped = payload.get("mapped_value")
        if spec.get("result_values_allowed", True) is False and (verbatim or structured or mapped):
            reasons.append(f"actions in family '{fam}' take no result value; record lifecycle via action_set_status "
                           "and clinical response as an observation")
        if status == "result_recorded" and self.default.get("verbatim_required_when_recorded", True) and not verbatim:
            reasons.append("verbatim_result is required when documentation_status=result_recorded")
        allowed = {f["name"]: f for f in spec.get("structured_fields", [])}
        for k, v in structured.items():
            if k not in allowed:
                reasons.append(f"structured field '{k}' is not defined for family '{fam or 'default'}'")
                continue
            f = allowed[k]
            if f.get("type") == "enum" and v not in f.get("values", []):
                reasons.append(f"structured field '{k}' value {v!r} not in {f.get('values')}")
            if f.get("type") in ("string", "text") and not isinstance(v, str):
                reasons.append(f"structured field '{k}' must be a string")
        if mapped is not None:
            params = (kg_props or {}).get("output_params")
            if not params:
                reasons.append("mapped_value given but the KG stores no output_params for this action")
            elif mapped not in params:
                reasons.append(f"mapped_value {mapped!r} is not one of the KG output_params {params}")
        return ValidationOutcome(not reasons, reasons, fam, self.schema_for(action_ref, kg_props))
