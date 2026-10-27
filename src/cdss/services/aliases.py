"""Explicit disease normalization from config/etiology_aliases.yaml.

No fuzzy matching, no fabricated ontology ids: an input resolves only if it equals a
verified identifier, a verified MONDO id, the canonical name, or a listed alias
(after name normalization). Used by the server and, later, by the benchmark scorer."""
from __future__ import annotations

from pathlib import Path
from typing import Optional

import yaml

from ..kg.normalize import name_variants, normalize_identifier, normalize_name
from .interfaces import NormalizedDisease


class AliasTable:
    def __init__(self, entries: list[dict], status: str = "draft", ambiguous: Optional[dict[str, list[str]]] = None) -> None:
        self.status = status
        self.entries = entries
        self._ambiguous = {normalize_name(k): list(v) for k, v in (ambiguous or {}).items()}
        self._by_identifier: dict[str, dict] = {}
        self._by_mondo: dict[str, dict] = {}
        self._by_name: dict[str, dict] = {}
        for e in entries:
            self._by_identifier[e["identifier"]] = e
            if e.get("mondo_id"):
                self._by_mondo[e["mondo_id"]] = e
            for nm in [e["canonical_name"], *e.get("aliases", [])]:
                for v in name_variants(nm):
                    prev = self._by_name.get(v)
                    if prev is not None and prev is not e:
                        raise ValueError(f"alias collision: '{v}' maps to {prev['identifier']} and {e['identifier']}")
                    self._by_name[v] = e

    @staticmethod
    def from_yaml(path: Path) -> "AliasTable":
        data = yaml.safe_load(Path(path).read_text()) or {}
        return AliasTable(data.get("etiologies", []), data.get("status", "draft"), data.get("ambiguous_abbreviations"))

    def _wrap(self, e: dict, via: str) -> NormalizedDisease:
        return NormalizedDisease(e["identifier"], e["canonical_name"], e.get("mondo_id"), e.get("etiology_class"), via)

    def ambiguous(self, text: str) -> list[str]:
        """Candidate identifiers for an ambiguous abbreviation; empty if not ambiguous."""
        return list(self._ambiguous.get(normalize_name(text), []))

    def canonicalize(self, text_or_id: str) -> Optional[NormalizedDisease]:
        if not text_or_id or not text_or_id.strip():
            return None
        if self.ambiguous(text_or_id):
            return None
        ident = normalize_identifier(text_or_id)
        if ident in self._by_identifier:
            return self._wrap(self._by_identifier[ident], "identifier")
        if ident in self._by_mondo:
            return self._wrap(self._by_mondo[ident], "mondo")
        for v in name_variants(text_or_id):
            if v in self._by_name:
                e = self._by_name[v]
                via = "name" if v == normalize_name(e["canonical_name"]) else "alias"
                return self._wrap(e, via)
        return None

    def identifiers(self) -> list[str]:
        return list(self._by_identifier)
