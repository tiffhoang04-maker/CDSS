"""Interactive, longitudinal intake: every field carries an explicit status."""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

FIELD_STATUSES = ("not_yet_asked", "unknown", "reported", "explicitly_absent", "not_documented_in_source")


class IntakeSchema:
    def __init__(self, data: dict) -> None:
        self.status = data.get("status", "draft")
        self.schema_version = data.get("schema_version", "intake-v1")
        self.fields: dict[str, dict] = {f["name"]: f for f in data.get("fields", [])}
        self.encounter_fields: dict[str, dict] = {f["name"]: f for f in data.get("encounter_fields", [])}
        self.registration_requires: list[str] = data.get("registration_requires", [])

    @staticmethod
    def from_yaml(path: Path) -> "IntakeSchema":
        return IntakeSchema(yaml.safe_load(Path(path).read_text()) or {})

    def describe(self) -> dict:
        return {"status": self.status, "schema_version": self.schema_version, "field_statuses": list(FIELD_STATUSES),
                "registration_requires": self.registration_requires, "fields": list(self.fields.values()),
                "encounter_fields": list(self.encounter_fields.values())}

    def normalize(self, fields: dict[str, Any], source: str) -> tuple[dict[str, dict], list[str]]:
        """Raw values become {status: reported, value}; dicts with 'status' are validated. Unknown names rejected."""
        out: dict[str, dict] = {}
        errors: list[str] = []
        now = datetime.now(timezone.utc).isoformat()
        for name, raw in (fields or {}).items():
            if name not in self.fields:
                errors.append(f"unknown intake field '{name}'; known: {sorted(self.fields)}")
                continue
            spec = self.fields[name]
            if isinstance(raw, dict) and "status" in raw:
                status, value = raw["status"], raw.get("value")
                if status not in FIELD_STATUSES:
                    errors.append(f"field '{name}': status {status!r} not in {FIELD_STATUSES}")
                    continue
                if status != "reported" and value not in (None, [], ""):
                    errors.append(f"field '{name}': status {status} must not carry a value")
                    continue
            else:
                status, value = "reported", raw
            if status == "reported":
                if spec.get("type") == "enum" and value not in spec.get("values", []):
                    errors.append(f"field '{name}': value {value!r} not in {spec.get('values')}")
                    continue
                if spec.get("type") == "integer" and not isinstance(value, int):
                    errors.append(f"field '{name}': integer required")
                    continue
                if spec.get("type", "").startswith("list") and not isinstance(value, list):
                    errors.append(f"field '{name}': list required (use status explicitly_absent for 'none')")
                    continue
                if isinstance(value, list) and len(value) == 0:
                    errors.append(f"field '{name}': empty list is ambiguous; use status explicitly_absent or unknown")
                    continue
            out[name] = {"status": status, "value": value if status == "reported" else None, "source": source,
                         "recorded_at": now}
        return out, errors

    def missing(self, fields: dict[str, dict]) -> list[dict]:
        """Fields with no entry (not_yet_asked) as structured items for the host to ask about."""
        return [{"name": n, "type": s.get("type"), "why_needed": s.get("why_needed"), "status": "not_yet_asked"}
                for n, s in self.fields.items() if n not in fields]
