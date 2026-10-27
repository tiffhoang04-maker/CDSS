"""Normalization of KG values and names. Pure functions, no I/O.

Design rules (verification report Part II §13-14):
  * identifiers are identity; names are only for grounding;
  * list properties may contain the strings "NULL"/"nan" -> None;
  * relationship properties may be pipe-delimited -> lists;
  * intra-article case numbering ("Case 1 treatment") must never reach a client;
  * provenance is derived from the identifier prefix first.
"""
from __future__ import annotations

import re
import unicodedata
from typing import Any, Iterable, Optional

from .schema import IDENTIFIER_NAMESPACES

_APOSTROPHES = "\u2019\u2018\u02bc\u0060\u00b4"
_PLACEHOLDERS = {"null", "nan", "none", "n/a", "na", ""}
_CASE_REF = re.compile(r"\bcase\s*#?\s*\d+\b", re.IGNORECASE)
CASE_REF_REPLACEMENT = "[case-ref redacted]"
_WS = re.compile(r"\s+")


def normalize_apostrophes(s: str) -> str:
    for ch in _APOSTROPHES:
        s = s.replace(ch, "'")
    return s


def normalize_name(s: Optional[str]) -> str:
    """Lower-case, NFKC, unified apostrophes, collapsed whitespace."""
    if s is None:
        return ""
    s = unicodedata.normalize("NFKC", s)
    s = normalize_apostrophes(s).lower().strip()
    return _WS.sub(" ", s)


def name_variants(s: Optional[str]) -> list[str]:
    """Deterministic matching variants: normalized, possessive-stripped, apostrophe-free."""
    base = normalize_name(s)
    if not base:
        return []
    out = [base]
    poss = re.sub(r"'s\b", "", base)
    if poss != base:
        out.append(_WS.sub(" ", poss).strip())
    noapos = base.replace("'", "")
    if noapos not in out:
        out.append(noapos)
    return out


def split_pipe(v: Any) -> list[str]:
    """'Ophthalmic | Topical / ophthalmic' -> ['Ophthalmic', 'Topical / ophthalmic']."""
    if v is None:
        return []
    if isinstance(v, (list, tuple)):
        items: list[str] = []
        for x in v:
            items.extend(split_pipe(x))
        return items
    parts = [p.strip() for p in str(v).split("|")]
    return [p for p in parts if p and p.lower() not in _PLACEHOLDERS]


def clean_scalar(v: Any) -> Any:
    if isinstance(v, str) and v.strip().lower() in _PLACEHOLDERS:
        return None
    return v


def clean_list(v: Any) -> list[Any]:
    """Keep positional alignment: placeholders become None, length preserved."""
    if v is None:
        return []
    if not isinstance(v, (list, tuple)):
        return [clean_scalar(v)]
    return [clean_scalar(x) for x in v]


def mask_case_refs(v: Any) -> Any:
    """Redact intra-article case numbering anywhere in a value (recursively)."""
    if isinstance(v, str):
        return _CASE_REF.sub(CASE_REF_REPLACEMENT, v)
    if isinstance(v, list):
        return [mask_case_refs(x) for x in v]
    if isinstance(v, tuple):
        return tuple(mask_case_refs(x) for x in v)
    if isinstance(v, dict):
        return {k: mask_case_refs(x) for k, x in v.items()}
    return v


def contains_case_ref(v: Any) -> bool:
    if isinstance(v, str):
        return bool(_CASE_REF.search(v))
    if isinstance(v, (list, tuple)):
        return any(contains_case_ref(x) for x in v)
    if isinstance(v, dict):
        return any(contains_case_ref(x) for x in v.values())
    return False


def identifier_namespace(identifier: Optional[str]) -> Optional[str]:
    if not identifier or ":" not in identifier:
        return None
    return identifier.split(":", 1)[0]


def provenance_layer(identifier: Optional[str]) -> str:
    """exmc | enhancement | ontology | unknown, from the identifier prefix only."""
    ns = identifier_namespace(identifier)
    return IDENTIFIER_NAMESPACES.get(ns, "unknown") if ns else "unknown"


def resource_type_of(props: dict) -> Optional[str]:
    """Resource typing uses the `resource_type` property, never subtype labels
    (41 enhancement resources carry only the MedKit label)."""
    return props.get("resource_type")


def is_original_medkit(props: dict) -> Optional[bool]:
    v = props.get("in_medkit")
    return v if isinstance(v, bool) else None


PROVENANCE_NOTE_NOT_ORIGINAL = (
    "This resource was added during knowledge graph enhancement and is not part of the "
    "original ExMC medkit representation. Its availability during an actual space mission "
    "is not established."
)


def provenance_note(props: dict) -> Optional[str]:
    im = is_original_medkit(props)
    if im is False:
        return PROVENANCE_NOTE_NOT_ORIGINAL
    if im is None:
        return "Original medkit membership cannot be determined from this record."
    return None


def normalize_identifier(s: Optional[str]) -> Optional[str]:
    """Trim and canonicalize prefix case for known namespaces (DOID:, HP:, MONDO:)."""
    if s is None:
        return None
    s = s.strip()
    for ns in ("DOID", "HP", "MONDO"):
        if s.upper().startswith(ns + ":"):
            return ns + ":" + s.split(":", 1)[1].strip()
    return s


def unique_preserving_order(items: Iterable[Any]) -> list[Any]:
    seen = set()
    out = []
    for x in items:
        if x not in seen:
            seen.add(x)
            out.append(x)
    return out
