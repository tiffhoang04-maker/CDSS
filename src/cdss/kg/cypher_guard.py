"""Bounded, auditable, read-only Cypher behind the LLM-facing `kg_cypher` tool.

This module is the *application-side* part of a layered boundary. It is explicitly
NOT sufficient on its own; the primary boundary is a read-only database account.
Layers, in order of trust:
  1. read-only Neo4j account (DBMS-enforced; configured outside this code);
  2. READ_ACCESS session mode (server rejects writes in read transactions);
  3. this guard: single statement, length cap, denied clauses/keywords, procedure
     allow-list, no USE/LOAD/SHOW/admin, denied property names;
  4. server-side timeout, client-side row cap;
  5. result projection through the KG property policy (allow-list by label/tier)
     and case-reference masking;
  6. full logging of query text, parameters, duration, rows, errors.
`kg_cypher` is registered only when config `dynamic_cypher.enabled` is true AND the adapter runs on the
dedicated read-only account (verified 2026-10-27 with scripts/verify_readonly_account.py).
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Optional

from .normalize import mask_case_refs
from .property_policy import PropertyPolicy, Tier

MAX_QUERY_CHARS_DEFAULT = 4000

# Clauses/keywords that are never allowed (writes, schema, admin, procedures-by-side-effect).
_DENIED_KEYWORDS = (
    "CREATE", "MERGE", "DELETE", "DETACH", "SET", "REMOVE", "DROP", "FOREACH", "LOAD",
    "PERIODIC", "TRANSACTIONS", "USE", "SHOW", "GRANT", "DENY", "REVOKE", "ALTER", "START",
    "STOP", "TERMINATE", "INSTALL", "PROFILE", "EXPLAIN", "ADMIN", "COMMIT",
)
_DENIED_SUBSTRINGS = ("apoc.", "dbms.", "db.create", "db.index", "db.constraints", "gds.", "tx.", "cdc.")

# Read-only metadata procedures that may be CALLed.
DEFAULT_ALLOWED_PROCEDURES = frozenset({
    "db.labels", "db.relationshipTypes", "db.propertyKeys", "db.schema.nodeTypeProperties",
    "db.schema.relTypeProperties", "db.schema.visualization",
})

_STRING_LITERAL = re.compile(r"'(?:\\'|[^'])*'|\"(?:\\\"|[^\"])*\"")
_LINE_COMMENT = re.compile(r"//[^\n]*")
_BLOCK_COMMENT = re.compile(r"/\*.*?\*/", re.DOTALL)
_CALL_PROC = re.compile(r"\bCALL\s+([A-Za-z_][\w.]*)\s*\(", re.IGNORECASE)
# Constructs that return property maps without a label context, bypassing label-aware projection.
_PROPERTIES_FN = re.compile(r"\bproperties\s*\(", re.IGNORECASE)
_MAP_PROJECTION = re.compile(r"[A-Za-z_]\w*\s*\{\s*\.")          # n{.*} or n{.name}
_DYNAMIC_PROP = re.compile(r"[A-Za-z_]\w*\s*\[")                   # n[$key] / n['key'] (also forbids list[idx])
_CALL_SUBQUERY = re.compile(r"\bCALL\s*(\([^)]*\))?\s*\{", re.IGNORECASE)
_WORD = re.compile(r"[A-Za-z_]\w*")


class CypherGuardError(ValueError):
    pass


@dataclass
class GuardPolicy:
    max_rows: int = 200
    timeout_s: float = 5.0
    max_query_chars: int = MAX_QUERY_CHARS_DEFAULT
    allowed_procedures: frozenset[str] = DEFAULT_ALLOWED_PROCEDURES
    allow_call_subqueries: bool = True
    denied_property_names: frozenset[str] = frozenset()
    required_limit: bool = False
    deny_untyped_maps: bool = True   # properties(), n{.*}, n[expr]; always True for LLM-facing dynamic Cypher


@dataclass
class ValidationResult:
    ok: bool
    reasons: list[str] = field(default_factory=list)
    stripped: str = ""


def _strip(text: str) -> str:
    t = _BLOCK_COMMENT.sub(" ", text)
    t = _LINE_COMMENT.sub(" ", t)
    t = _STRING_LITERAL.sub("''", t)
    return t


def validate_query(text: str, policy: GuardPolicy) -> ValidationResult:
    reasons: list[str] = []
    if not isinstance(text, str) or not text.strip():
        return ValidationResult(False, ["empty query"])
    if len(text) > policy.max_query_chars:
        reasons.append(f"query longer than {policy.max_query_chars} characters")
    stripped = _strip(text)
    body = stripped.strip().rstrip(";")
    if ";" in body:
        reasons.append("multiple statements are not allowed")
    upper_words = {w.upper() for w in _WORD.findall(stripped)}
    for kw in _DENIED_KEYWORDS:
        if kw in upper_words:
            reasons.append(f"denied clause or keyword: {kw}")
    low = stripped.lower()
    for sub in _DENIED_SUBSTRINGS:
        if sub in low:
            reasons.append(f"denied namespace: {sub}")
    for m in _CALL_PROC.finditer(stripped):
        proc = m.group(1)
        if proc not in policy.allowed_procedures:
            reasons.append(f"procedure not allow-listed: {proc}")
    if _CALL_SUBQUERY.search(stripped) and not policy.allow_call_subqueries:
        reasons.append("CALL subqueries are not allowed")
    if policy.deny_untyped_maps:
        if _PROPERTIES_FN.search(stripped):
            reasons.append("properties() is not allowed; return nodes/relationships or named properties")
        if _MAP_PROJECTION.search(stripped):
            reasons.append("map projections (n{.*}) are not allowed; return nodes or named properties")
        if _DYNAMIC_PROP.search(stripped):
            reasons.append("dynamic property access (n[expr]) is not allowed; use named properties")
    for prop in policy.denied_property_names:
        if re.search(rf"\b{re.escape(prop)}\b", stripped):
            reasons.append(f"property not accessible: {prop}")
    if policy.required_limit and not re.search(r"\bLIMIT\b", stripped, re.IGNORECASE):
        reasons.append("a LIMIT clause is required")
    return ValidationResult(not reasons, reasons, stripped)


# ------------------------------------------------------------------ result projection

def _is_node(v: Any) -> bool:
    return hasattr(v, "labels") and hasattr(v, "element_id") and hasattr(v, "items") and not hasattr(v, "type")


def _is_rel(v: Any) -> bool:
    return hasattr(v, "type") and hasattr(v, "element_id") and hasattr(v, "items") and hasattr(v, "start_node")


def _is_path(v: Any) -> bool:
    return hasattr(v, "nodes") and hasattr(v, "relationships") and hasattr(v, "start_node")


def project_value(v: Any, policy: PropertyPolicy, tier: Tier = Tier.CLINICAL) -> Any:
    """Project graph entities through the property policy; mask case refs in all strings."""
    if _is_path(v):
        return {"nodes": [project_value(n, policy, tier) for n in v.nodes],
                "relationships": [project_value(r, policy, tier) for r in v.relationships]}
    if _is_node(v):
        labels = sorted(v.labels)
        props = policy.filter_node_props(labels, dict(v.items()), tier)
        return {"_kind": "node", "labels": labels, "element_id": v.element_id, "properties": mask_case_refs(props)}
    if _is_rel(v):
        props = policy.filter_rel_props(v.type, dict(v.items()), tier)
        return {"_kind": "relationship", "type": v.type, "element_id": v.element_id,
                "start_element_id": getattr(v.start_node, "element_id", None),
                "end_element_id": getattr(v.end_node, "element_id", None), "properties": mask_case_refs(props)}
    if isinstance(v, dict):
        # defence in depth: a bare map cannot be attributed to a label, so any key that is INTERNAL for
        # some label is dropped regardless of origin
        internal = policy.internal_property_names()
        return {k: project_value(x, policy, tier) for k, x in v.items() if k not in internal}
    if isinstance(v, (list, tuple)):
        return [project_value(x, policy, tier) for x in v]
    return mask_case_refs(v)


@dataclass
class BoundedResult:
    rows: list[dict]
    truncated: bool
    row_count: int
    query_id: Optional[str]


class BoundedCypherExecutor:
    """Validates, executes (READ_ACCESS, timeout, row cap) and projects results.

    `runner(cypher, params, max_rows, timeout_s) -> (records, truncated, query_id)` is injected so
    the guard is testable with fixtures and never bypasses the adapter's logging."""

    def __init__(self, runner, policy: GuardPolicy, property_policy: PropertyPolicy) -> None:
        self._runner = runner
        self.policy = policy
        self.property_policy = property_policy

    def execute(self, cypher: str, params: Optional[dict] = None) -> BoundedResult:
        v = validate_query(cypher, self.policy)
        if not v.ok:
            raise CypherGuardError("; ".join(v.reasons))
        if params:
            for k in params:
                if not re.fullmatch(r"[A-Za-z_]\w*", k):
                    raise CypherGuardError(f"invalid parameter name: {k}")
        records, truncated, qid = self._runner(cypher, params or {}, self.policy.max_rows, self.policy.timeout_s)
        rows = [{k: project_value(val, self.property_policy) for k, val in rec.items()} for rec in records]
        return BoundedResult(rows, truncated, len(rows), qid)
