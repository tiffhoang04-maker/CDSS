"""Read-only Neo4j adapter.

Defence layers (none is sufficient alone; see docs/cypher_security_plan.md):
  1. dedicated read-only database account when configured (least privilege);
  2. every session opened with READ_ACCESS;
  3. only named queries from `queries.py` unless the bounded guard explicitly allows;
  4. server-side query timeout and client-side row cap;
  5. every query, parameter set (redacted), duration, row count and error is logged
     through a telemetry sink.
"""
from __future__ import annotations

import contextvars
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable, Optional, Protocol
from uuid import uuid4

from neo4j import GraphDatabase, Query, READ_ACCESS

from ..settings import Settings
from . import queries as Q
from .schema import NODE_LABELS, REL_TYPES


# Encounter context for telemetry: set by the tool wrapper for the duration of a tool call so that
# encounter-related named queries are attributable without threading encounter ids through every service.
current_encounter_id: contextvars.ContextVar[Optional[str]] = contextvars.ContextVar("cdss_current_encounter_id", default=None)
current_channel: contextvars.ContextVar[Optional[str]] = contextvars.ContextVar("cdss_current_channel", default=None)

QUERY_CATEGORIES = ("startup", "named", "dynamic")


@dataclass
class QueryRecord:
    query_id: str
    name: str
    cypher: str
    params: dict
    started_at: float
    duration_ms: float
    rows: int
    truncated: bool
    error: Optional[str] = None
    run_id: Optional[str] = None
    encounter_id: Optional[str] = None
    category: str = "named"       # startup | named | dynamic


class QueryTelemetrySink(Protocol):
    def record_query(self, rec: QueryRecord) -> None: ...


class InMemoryTelemetry:
    def __init__(self) -> None:
        self.records: list[QueryRecord] = []

    def record_query(self, rec: QueryRecord) -> None:
        self.records.append(rec)


class KGReadError(RuntimeError):
    pass


_REDACT_KEYS = {"password", "secret", "token"}


def redact_params(params: dict) -> dict:
    return {k: ("<redacted>" if k.lower() in _REDACT_KEYS else v) for k, v in (params or {}).items()}


@dataclass
class ExecResult:
    """Rows plus the exact telemetry query_id generated for this execution."""
    rows: list[dict]
    truncated: bool
    query_id: str
    duration_ms: float


@dataclass
class SelfTestReport:
    ok: bool
    node_count: int
    rel_count: int
    labels_present: list[str]
    labels_missing: list[str]
    labels_unexpected: list[str]
    rel_types_present: list[str]
    rel_types_missing: list[str]
    rel_types_unexpected: list[str]
    etiology_count: int
    notes: list[str] = field(default_factory=list)


class KGAdapter:
    """Thin, read-only adapter. Construct with `settings`; pass `driver` to inject a fake."""

    def __init__(
        self,
        settings: Settings,
        driver: Any = None,
        telemetry: Optional[QueryTelemetrySink] = None,
        use_readonly_account: bool = False,
        run_id: Optional[str] = None,
    ) -> None:
        self.settings = settings
        self.telemetry = telemetry or InMemoryTelemetry()
        self.run_id = run_id
        self.database = settings.neo4j_database
        self.timeout_s = settings.query_timeout_s
        self.max_rows = settings.max_rows
        self.default_category = "named"   # context sets "startup" during initialisation
        self.using_readonly_account = False
        if driver is not None:
            self._driver = driver
        else:
            if use_readonly_account:
                if not settings.has_readonly_account:
                    raise KGReadError("read-only account requested but NEO4J_RO_USERNAME/PASSWORD not configured")
                auth = (settings.neo4j_ro_username, settings.neo4j_ro_password)
                self.using_readonly_account = True
            else:
                auth = (settings.neo4j_username, settings.neo4j_password)
            self._driver = GraphDatabase.driver(settings.neo4j_uri, auth=auth)

    # -- lifecycle -----------------------------------------------------------------
    def close(self) -> None:
        try:
            self._driver.close()
        except Exception:  # pragma: no cover
            pass

    def verify_connectivity(self) -> None:
        self._driver.verify_connectivity()

    def session(self):
        return self._driver.session(database=self.database, default_access_mode=READ_ACCESS)

    # -- execution -----------------------------------------------------------------
    def _execute(self, name: str, cypher: str, params: dict, *, max_rows: Optional[int] = None,
                 encounter_id: Optional[str] = None, raw: bool = False) -> tuple[list[dict], bool]:
        r = self.execute_with_id(name, cypher, params, max_rows=max_rows, encounter_id=encounter_id, raw=raw)
        return r.rows, r.truncated

    def execute_with_id(self, name: str, cypher: str, params: dict, *, max_rows: Optional[int] = None,
                        encounter_id: Optional[str] = None, raw: bool = False,
                        timeout_s: Optional[float] = None, category: Optional[str] = None) -> ExecResult:
        """Execute and return rows together with the query_id written to telemetry for this exact call.
        raw=True keeps neo4j Node/Relationship/Path objects (needed so the Cypher guard can project them
        through the property allow-list); raw=False returns plain dicts via Record.data()."""
        cap = max_rows if max_rows is not None else self.max_rows
        qid = uuid4().hex
        t0 = time.time()
        cat = category or self.default_category
        if cat not in QUERY_CATEGORIES:
            raise KGReadError(f"unknown query category {cat}")
        enc = encounter_id if encounter_id is not None else current_encounter_id.get()
        rows: list[dict] = []
        truncated = False
        err: Optional[str] = None
        try:
            with self.session() as s:
                result = s.run(Query(cypher, timeout=timeout_s if timeout_s is not None else self.timeout_s), params or {})
                for rec in result:
                    if len(rows) >= cap:
                        truncated = True
                        break
                    rows.append({k: rec[k] for k in rec.keys()} if raw else rec.data())
        except Exception as e:  # noqa: BLE001
            err = f"{type(e).__name__}: {e}"
            raise KGReadError(err) from e
        finally:
            duration = (time.time() - t0) * 1000.0
            self.telemetry.record_query(QueryRecord(
                query_id=qid, name=name, cypher=cypher, params=redact_params(params),
                started_at=t0, duration_ms=duration, rows=len(rows),
                truncated=truncated, error=err, run_id=self.run_id, encounter_id=enc, category=cat,
            ))
        return ExecResult(rows, truncated, qid, duration)

    def run_named(self, name: str, encounter_id: Optional[str] = None, **params: Any) -> list[dict]:
        if name not in Q.NAMED_QUERIES:
            raise KGReadError(f"unknown named query: {name}")
        rows, _ = self._execute(name, Q.NAMED_QUERIES[name], params, encounter_id=encounter_id)
        return rows

    def run_named_capped(self, name: str, max_rows: int, **params: Any) -> tuple[list[dict], bool]:
        if name not in Q.NAMED_QUERIES:
            raise KGReadError(f"unknown named query: {name}")
        return self._execute(name, Q.NAMED_QUERIES[name], params, max_rows=max_rows)

    def stream_named(self, name: str, **params: Any) -> Iterable[dict]:
        """Uncapped iterator for snapshot export only (still READ_ACCESS, still logged)."""
        if name not in Q.NAMED_QUERIES:
            raise KGReadError(f"unknown named query: {name}")
        cypher = Q.NAMED_QUERIES[name]
        qid = uuid4().hex
        t0 = time.time()
        n = 0
        err = None
        try:
            with self.session() as s:
                for rec in s.run(Query(cypher, timeout=max(self.timeout_s, 120.0)), params or {}):
                    n += 1
                    yield rec.data()
        except Exception as e:  # noqa: BLE001
            err = f"{type(e).__name__}: {e}"
            raise KGReadError(err) from e
        finally:
            self.telemetry.record_query(QueryRecord(qid, name, cypher, redact_params(params), t0,
                                                    (time.time() - t0) * 1000.0, n, False, err, self.run_id,
                                                    current_encounter_id.get(), self.default_category))

    # -- metadata ------------------------------------------------------------------
    def self_test(self) -> SelfTestReport:
        counts = self.run_named("graph_counts")[0]
        labels = {r["label"] for r in self.run_named("label_counts")}
        rels = {r["t"] for r in self.run_named("rel_type_counts")}
        etis = self.run_named("etiology_nodes")
        notes = []
        if len(etis) != 13:
            notes.append(f"expected 13 etiology nodes, found {len(etis)}")
        missing_l, unexpected_l = sorted(NODE_LABELS - labels), sorted(labels - NODE_LABELS)
        missing_r, unexpected_r = sorted(REL_TYPES - rels), sorted(rels - REL_TYPES)
        ok = not (missing_l or missing_r or unexpected_l or unexpected_r or notes)
        return SelfTestReport(ok, counts["nodes"], counts["rels"], sorted(labels), missing_l, unexpected_l,
                              sorted(rels), missing_r, unexpected_r, len(etis), notes)
