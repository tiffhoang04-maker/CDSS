"""Interactive, longitudinal intake: every field carries an explicit status."""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

FIELD_STATUSES = ("not_yet_asked", "unknown", "reported", "explicitly_absent", "not_documented_in_source")
_STATUS_WORDS = {"not documented": "not_documented_in_source", "not documented in source": "not_documented_in_source",
                 "not documented in the case": "not_documented_in_source", "undocumented": "not_documented_in_source",
                 "unknown": "unknown", "not known": "unknown", "none": "explicitly_absent", "no": "explicitly_absent",
                 "nkda": "explicitly_absent", "denied": "explicitly_absent", "not yet asked": "not_yet_asked"}


class IntakeSchema:
    def __init__(self, data: dict) -> None:
        self.status = data.get("status", "draft")
        self.schema_version = data.get("schema_version", "intake-v1")
        self.fields: dict[str, dict] = {f["name"]: f for f in data.get("fields", [])}
        self.encounter_fields: dict[str, dict] = {f["name"]: f for f in data.get("encounter_fields", [])}
        self.registration_requires: list[str] = data.get("registration_requires", [])
        self.aliases: dict[str, str] = {k: v for k, v in (data.get("aliases") or {}).items() if v in self.fields}
        self.last_aliases: dict[str, str] = {}

    @staticmethod
    def from_yaml(path: Path) -> "IntakeSchema":
        return IntakeSchema(yaml.safe_load(Path(path).read_text()) or {})

    def describe(self) -> dict:
        return {"status": self.status, "schema_version": self.schema_version, "field_statuses": list(FIELD_STATUSES), "aliases": self.aliases,
                "registration_requires": self.registration_requires, "fields": list(self.fields.values()),
                "encounter_fields": list(self.encounter_fields.values())}

    def normalize(self, fields: dict[str, Any], source: str) -> tuple[dict[str, dict], list[str]]:
        """Raw values become {status: reported, value}; dicts with 'status' are validated. Unknown names rejected."""
        out: dict[str, dict] = {}
        errors: list[str] = []
        applied: dict[str, str] = {}
        now = datetime.now(timezone.utc).isoformat()
        for name, raw in (fields or {}).items():
            if name not in self.fields and name in self.aliases:
                applied[name] = self.aliases[name]
                name = self.aliases[name]
            if name not in self.fields:
                errors.append(f"unknown intake field '{name}'; known: {sorted(self.fields)}; aliases: {self.aliases}")
                continue
            spec = self.fields[name]
            if isinstance(raw, str) and spec.get("type", "").startswith("list") and raw.strip().lower() in _STATUS_WORDS:
                raw = {"status": _STATUS_WORDS[raw.strip().lower()]}      # "not documented" / "unknown" / "none" on a list field
            if isinstance(raw, str) and spec.get("type", "").startswith("list"):
                errors.append(f"field '{name}': a single agent must be given as a list item (e.g. [{{\"agent\": \"{raw}\"}}]); plain strings are "
                              "accepted only for 'not documented', 'unknown' or 'none'")
                continue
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
                item_fields = spec.get("item_fields")
                if isinstance(value, list) and item_fields:
                    key = item_fields[0]
                    bad = [i for i in value if not (isinstance(i, dict) and i.get(key))]
                    if bad:
                        errors.append(f"field '{name}': each item must be an object with '{key}' (fields {item_fields}); to record that the "
                                      f"source does not document it, pass {{\"status\": \"not_documented_in_source\"}} as the field value, not inside the list")
                        continue
            out[name] = {"status": status, "value": value if status == "reported" else None, "source": source,
                         "recorded_at": now}
        self.last_aliases = applied
        return out, errors

    def missing(self, fields: dict[str, dict]) -> list[dict]:
        """Fields with no entry (not_yet_asked) as structured items for the host to ask about."""
        return [{"name": n, "type": s.get("type"), "why_needed": s.get("why_needed"), "status": "not_yet_asked"}
                for n, s in self.fields.items() if n not in fields]
