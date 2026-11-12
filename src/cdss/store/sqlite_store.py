"""SQLite backend: WAL, single-writer transactions (BEGIN IMMEDIATE), schema versioning,
append-only events with per-encounter contiguous `seq`, replay-derived cached state,
JSON bundle export, review queue, and a query-telemetry table."""
from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from ..kg.adapter import QueryRecord, redact_params
from .derive import derive_state
from .interface import (EncounterClosed, IllegalTransition, InvalidEvent, IsolationViolation, NotFound, Store,
                        StoreError)
from .models import (DerivedState, Encounter, EncounterMode, Event, EventInput, EventSource, EventType,
                     LEGAL_TRANSITIONS, OperatorProfile, Patient, PatientFieldChange, PlanCommitPayload,
                     ReviewQueueItem, WorkflowStage, WorkflowTransitionPayload, new_id, utcnow)

SCHEMA_VERSION = 3

_MIGRATIONS: dict[int, list[str]] = {
    1: [
        "CREATE TABLE IF NOT EXISTS schema_migrations (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)",
        """CREATE TABLE IF NOT EXISTS patient (
            patient_id TEXT PRIMARY KEY, created_at TEXT NOT NULL, schema_version TEXT NOT NULL,
            fields_json TEXT NOT NULL)""",
        """CREATE TABLE IF NOT EXISTS patient_history (
            change_id TEXT PRIMARY KEY, patient_id TEXT NOT NULL REFERENCES patient(patient_id),
            changed_at TEXT NOT NULL, reason TEXT NOT NULL, previous_fields_json TEXT NOT NULL,
            new_fields_json TEXT NOT NULL)""",
        """CREATE TABLE IF NOT EXISTS encounter (
            encounter_id TEXT PRIMARY KEY, patient_id TEXT NOT NULL REFERENCES patient(patient_id),
            operator_profile TEXT NOT NULL, mode TEXT NOT NULL, schema_version TEXT NOT NULL,
            opened_at TEXT NOT NULL, closed_at TEXT, chief_complaint TEXT)""",
        """CREATE TABLE IF NOT EXISTS event (
            event_id TEXT PRIMARY KEY, encounter_id TEXT NOT NULL REFERENCES encounter(encounter_id),
            seq INTEGER NOT NULL, ts TEXT NOT NULL, source TEXT NOT NULL, type TEXT NOT NULL,
            payload_json TEXT NOT NULL, supersedes_event_id TEXT, kg_fingerprint TEXT, code_version TEXT,
            UNIQUE(encounter_id, seq))""",
        "CREATE INDEX IF NOT EXISTS ix_event_encounter ON event(encounter_id, seq)",
        """CREATE TABLE IF NOT EXISTS derived_state (
            encounter_id TEXT PRIMARY KEY REFERENCES encounter(encounter_id), last_seq INTEGER NOT NULL,
            state_json TEXT NOT NULL, state_hash TEXT NOT NULL, updated_at TEXT NOT NULL)""",
        """CREATE TABLE IF NOT EXISTS review_queue (
            item_id TEXT PRIMARY KEY, created_at TEXT NOT NULL, source_document TEXT NOT NULL,
            source_location TEXT, subject TEXT NOT NULL, relationship TEXT NOT NULL, object TEXT NOT NULL,
            normalized_ids_json TEXT NOT NULL, extraction_method TEXT NOT NULL, review_status TEXT NOT NULL,
            reviewer TEXT, approved_at TEXT, target_kg_version TEXT)""",
        """CREATE TABLE IF NOT EXISTS telemetry_query (
            query_id TEXT PRIMARY KEY, run_id TEXT, encounter_id TEXT, name TEXT NOT NULL, cypher TEXT NOT NULL,
            params_json TEXT NOT NULL, started_at REAL NOT NULL, duration_ms REAL NOT NULL, rows INTEGER NOT NULL,
            truncated INTEGER NOT NULL, error TEXT)""",
    ],
    2: [
        """CREATE TABLE IF NOT EXISTS telemetry_tool (
            call_id TEXT PRIMARY KEY, run_id TEXT, encounter_id TEXT, tool TEXT NOT NULL, started_at REAL NOT NULL,
            duration_ms REAL NOT NULL, ok INTEGER NOT NULL, error TEXT, arg_keys TEXT)""",
    ],
    3: [
        "ALTER TABLE telemetry_query ADD COLUMN category TEXT NOT NULL DEFAULT 'named'",
        "ALTER TABLE telemetry_tool ADD COLUMN channel TEXT",
    ],
}


def _j(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, default=str)


class SQLiteStore(Store):
    def __init__(self, path: str | Path, code_version: Optional[str] = None) -> None:
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(self.path, isolation_level=None, check_same_thread=False, timeout=10.0)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL") if self.path != ":memory:" else None
        self._conn.execute("PRAGMA foreign_keys=ON")
        self._conn.execute("PRAGMA busy_timeout=5000")
        self.code_version = code_version
        self._migrate()

    # ------------------------------------------------------------- infrastructure
    def _migrate(self) -> None:
        with self._tx():
            self._conn.execute(_MIGRATIONS[1][0])
            applied = {r[0] for r in self._conn.execute("SELECT version FROM schema_migrations")}
            for v in sorted(_MIGRATIONS):
                if v in applied:
                    continue
                for stmt in _MIGRATIONS[v]:
                    self._conn.execute(stmt)
                self._conn.execute("INSERT INTO schema_migrations(version, applied_at) VALUES (?, ?)",
                                   (v, utcnow().isoformat()))

    def schema_version(self) -> int:
        row = self._conn.execute("SELECT MAX(version) FROM schema_migrations").fetchone()
        return int(row[0] or 0)

    class _Tx:
        def __init__(self, store: "SQLiteStore") -> None:
            self.s = store

        def __enter__(self):
            self.s._lock.acquire()
            self.s._conn.execute("BEGIN IMMEDIATE")
            return self.s._conn

        def __exit__(self, exc_type, exc, tb):
            try:
                if exc_type is None:
                    self.s._conn.execute("COMMIT")
                else:
                    self.s._conn.execute("ROLLBACK")
            finally:
                self.s._lock.release()
            return False

    def _tx(self) -> "_Tx":
        return SQLiteStore._Tx(self)

    def close(self) -> None:
        self._conn.close()

    # ------------------------------------------------------------- patients
    def create_patient(self, fields: dict[str, Any], schema_version: str) -> Patient:
        p = Patient(fields=fields, schema_version=schema_version)
        with self._tx() as c:
            c.execute("INSERT INTO patient VALUES (?,?,?,?)",
                      (p.patient_id, p.created_at.isoformat(), p.schema_version, _j(p.fields)))
        return p

    def get_patient(self, patient_id: str) -> Patient:
        r = self._conn.execute("SELECT * FROM patient WHERE patient_id=?", (patient_id,)).fetchone()
        if r is None:
            raise NotFound(f"patient {patient_id}")
        return Patient(patient_id=r["patient_id"], created_at=datetime.fromisoformat(r["created_at"]),
                       schema_version=r["schema_version"], fields=json.loads(r["fields_json"]))

    def find_patients(self, name_query: str) -> list[Patient]:
        from ..kg.normalize import normalize_name
        q = normalize_name(name_query)
        out = []
        for r in self._conn.execute("SELECT * FROM patient"):
            fields = json.loads(r["fields_json"])
            names = [fields.get(k) for k in ("name", "display_name", "full_name") if fields.get(k)]
            if any(q and q in normalize_name(str(n)) for n in names):
                out.append(Patient(patient_id=r["patient_id"], created_at=datetime.fromisoformat(r["created_at"]),
                                   schema_version=r["schema_version"], fields=fields))
        return out

    def update_patient(self, patient_id: str, fields: dict[str, Any], reason: str) -> PatientFieldChange:
        if not reason or not reason.strip():
            raise StoreError("update_patient requires a reason")
        with self._tx() as c:
            cur = self.get_patient(patient_id)
            new_fields = {**cur.fields, **fields}
            ch = PatientFieldChange(patient_id=patient_id, reason=reason, previous_fields=cur.fields,
                                    new_fields=new_fields)
            c.execute("INSERT INTO patient_history VALUES (?,?,?,?,?,?)",
                      (ch.change_id, patient_id, ch.changed_at.isoformat(), reason, _j(cur.fields), _j(new_fields)))
            c.execute("UPDATE patient SET fields_json=? WHERE patient_id=?", (_j(new_fields), patient_id))
        return ch

    def patient_history(self, patient_id: str) -> list[PatientFieldChange]:
        rows = self._conn.execute("SELECT * FROM patient_history WHERE patient_id=? ORDER BY changed_at",
                                  (patient_id,)).fetchall()
        return [PatientFieldChange(change_id=r["change_id"], patient_id=r["patient_id"],
                                   changed_at=datetime.fromisoformat(r["changed_at"]), reason=r["reason"],
                                   previous_fields=json.loads(r["previous_fields_json"]),
                                   new_fields=json.loads(r["new_fields_json"])) for r in rows]

    # ------------------------------------------------------------- encounters
    def open_encounter(self, patient_id: str, operator_profile: OperatorProfile, mode: EncounterMode,
                       chief_complaint: Optional[str] = None, code_version: Optional[str] = None,
                       kg_fingerprint: Optional[str] = None) -> Encounter:
        self.get_patient(patient_id)
        e = Encounter(patient_id=patient_id, operator_profile=operator_profile, mode=mode,
                      chief_complaint=chief_complaint)
        with self._tx() as c:
            c.execute("INSERT INTO encounter VALUES (?,?,?,?,?,?,?,?)",
                      (e.encounter_id, patient_id, e.operator_profile.value, e.mode.value, e.schema_version,
                       e.opened_at.isoformat(), None, chief_complaint))
            self._append_locked(c, e, EventInput(source=EventSource.system, type=EventType.encounter_opened,
                                                 payload={"chief_complaint": chief_complaint},
                                                 kg_fingerprint=kg_fingerprint), code_version)
        return e

    def _row_to_encounter(self, r) -> Encounter:
        return Encounter(encounter_id=r["encounter_id"], patient_id=r["patient_id"],
                         operator_profile=OperatorProfile(r["operator_profile"]), mode=EncounterMode(r["mode"]),
                         schema_version=r["schema_version"], opened_at=datetime.fromisoformat(r["opened_at"]),
                         closed_at=datetime.fromisoformat(r["closed_at"]) if r["closed_at"] else None,
                         chief_complaint=r["chief_complaint"])

    def get_encounter(self, patient_id: str, encounter_id: str) -> Encounter:
        r = self._conn.execute("SELECT * FROM encounter WHERE encounter_id=?", (encounter_id,)).fetchone()
        if r is None:
            raise NotFound(f"encounter {encounter_id}")
        if r["patient_id"] != patient_id:
            raise IsolationViolation("encounter does not belong to the given patient")
        return self._row_to_encounter(r)

    def list_encounters(self, patient_id: str) -> list[Encounter]:
        rows = self._conn.execute("SELECT * FROM encounter WHERE patient_id=? ORDER BY opened_at", (patient_id,))
        return [self._row_to_encounter(r) for r in rows]

    # ------------------------------------------------------------- events
    def _events_locked(self, c, encounter_id: str, since_seq: int = 0) -> list[Event]:
        rows = c.execute("SELECT * FROM event WHERE encounter_id=? AND seq>? ORDER BY seq",
                         (encounter_id, since_seq)).fetchall()
        return [Event(event_id=r["event_id"], encounter_id=r["encounter_id"], seq=r["seq"],
                      ts=datetime.fromisoformat(r["ts"]), source=EventSource(r["source"]), type=EventType(r["type"]),
                      payload=json.loads(r["payload_json"]), supersedes_event_id=r["supersedes_event_id"],
                      kg_fingerprint=r["kg_fingerprint"], code_version=r["code_version"]) for r in rows]

    def _append_locked(self, c, enc: Encounter, ev: EventInput, code_version: Optional[str]) -> Event:
        try:
            payload_model = ev.validated_payload()
        except Exception as e:  # noqa: BLE001
            raise InvalidEvent(f"invalid payload for {ev.type.value}: {e}") from e
        prior = self._events_locked(c, enc.encounter_id)
        state = derive_state(enc, prior) if prior else None
        if state is not None and state.closed:
            raise EncounterClosed("encounter is closed; no further events accepted")
        if ev.type == EventType.encounter_opened and prior:
            raise InvalidEvent("encounter_opened may only be the first event")
        if ev.type == EventType.workflow_transition:
            wt: WorkflowTransitionPayload = payload_model  # type: ignore[assignment]
            current = state.stage if state else WorkflowStage.intake
            if wt.from_stage != current:
                raise IllegalTransition(f"from_stage {wt.from_stage.value} does not match current {current.value}")
            if wt.to_stage not in LEGAL_TRANSITIONS[current]:
                raise IllegalTransition(f"transition {current.value} -> {wt.to_stage.value} is not legal")
        if ev.type == EventType.correction:
            target = payload_model.target_event_id  # type: ignore[attr-defined]
            if not any(p.event_id == target for p in prior):
                raise InvalidEvent("correction target event does not exist in this encounter")
        if ev.type == EventType.plan_committed:
            pc: PlanCommitPayload = payload_model  # type: ignore[assignment]
            current_seq = prior[-1].seq if prior else 0
            if pc.basis_last_seq != current_seq:
                raise InvalidEvent(f"plan basis_last_seq {pc.basis_last_seq} does not match the encounter's last_seq {current_seq}; "
                                   "the snapshot must be taken from current state")
            known = {p.event_id: p for p in prior}
            for rid in pc.recommendation_event_ids:
                if rid not in known or known[rid].type != EventType.recommendation:
                    raise InvalidEvent(f"recommendation_event_id {rid} is not a recommendation event in this encounter")
            if pc.supersedes_plan_event_id and (pc.supersedes_plan_event_id not in known
                                                or known[pc.supersedes_plan_event_id].type != EventType.plan_committed):
                raise InvalidEvent("supersedes_plan_event_id is not a plan_committed event in this encounter")
        if enc.mode in (EncounterMode.retrospective_benchmark, EncounterMode.interactive_simulation):
            self._benchmark_gates(ev, payload_model, state, interactive=enc.mode == EncounterMode.interactive_simulation)
        if ev.supersedes_event_id and not any(p.event_id == ev.supersedes_event_id for p in prior):
            raise InvalidEvent("supersedes_event_id does not exist in this encounter")
        seq = (prior[-1].seq + 1) if prior else 1
        event = Event(event_id=new_id("ev"), encounter_id=enc.encounter_id, seq=seq, ts=ev.ts or utcnow(),
                      source=ev.source, type=ev.type, payload=payload_model.model_dump(mode="json"),
                      supersedes_event_id=ev.supersedes_event_id, kg_fingerprint=ev.kg_fingerprint,
                      code_version=code_version or self.code_version)
        c.execute("INSERT INTO event VALUES (?,?,?,?,?,?,?,?,?,?)",
                  (event.event_id, event.encounter_id, event.seq, event.ts.isoformat(), event.source.value,
                   event.type.value, _j(event.payload), event.supersedes_event_id, event.kg_fingerprint,
                   event.code_version))
        new_state = derive_state(enc, prior + [event])
        c.execute("INSERT OR REPLACE INTO derived_state VALUES (?,?,?,?,?)",
                  (enc.encounter_id, new_state.last_seq, _j(new_state.model_dump(mode="json")), new_state.state_hash,
                   utcnow().isoformat()))
        if ev.type == EventType.closure:
            c.execute("UPDATE encounter SET closed_at=? WHERE encounter_id=?", (event.ts.isoformat(), enc.encounter_id))
        return event

    @staticmethod
    def _benchmark_gates(ev: EventInput, payload_model, state: Optional[DerivedState], interactive: bool = False) -> None:
        """Prospective-checkpoint gates. Active in retrospective_benchmark and interactive_simulation so that live mode keeps the
        plain stage graph. Rejections are instructive: the model can repair and retry.
        interactive_simulation adds request-driven disclosure: a result is accepted only for a requested action, and after the
        first request every observation must cite the request it answers. The differential-before-investigation rule is
        enforced at request time there (exam results may precede the differential)."""
        has_plan = bool(state and state.active_plan_event_id)
        if interactive:
            if ev.type == EventType.result and not (state and payload_model.action_ref in state.requested_actions):
                raise InvalidEvent(f"result for {payload_model.action_ref} rejected: that action was not requested. In interactive mode "
                                   "only requested information is disclosed; request it with information_request first")
            if ev.type == EventType.observation and state and state.requests:
                rid = payload_model.request_event_id
                if not rid:
                    raise InvalidEvent("after the opening presentation every observation must answer a request: pass request_event_id "
                                       "(and question_index for a specific question) from the information_request it answers")
                if not any(r["event_id"] == rid for r in state.requests):
                    raise InvalidEvent(f"request_event_id {rid} is not an information_request in this encounter")
        elif ev.type == EventType.result and not (state and state.differential):
            raise InvalidEvent("a result cannot be recorded before a working differential exists: record what you suspect with "
                               "dx_propose_differential (and the workup you would order with action_propose) before entering results")
        if ev.type == EventType.workflow_transition:
            to = payload_model.to_stage
            if to == WorkflowStage.treatment and not has_plan:
                raise IllegalTransition("entering 'treatment' requires a committed prospective plan: call kg_treatments_for_disease, "
                                        "dx_readiness_check, rx_recommend (or decide deferred/escalated/no_kg_supported_plan), then plan_commit")
            if to == WorkflowStage.monitoring:
                plan = state.plan_commits[-1] if has_plan else None
                if plan is None or not (plan["monitoring_action_refs"] or plan["monitoring_gap"]):
                    raise IllegalTransition("entering 'monitoring' requires a committed plan with monitoring_action_refs or an explicit "
                                            "monitoring_gap (plan_commit)")
        if ev.type == EventType.case_finalized and state and state.reassessment_pending:
            acked = set(payload_model.acknowledged_end_state_event_ids)
            if acked and set(state.new_information_after_plan) <= acked:
                return      # the model declared the pending information end-state with a recorded reason; plan stands
            raise InvalidEvent(f"{len(state.new_information_after_plan)} new finding(s)/result(s) were recorded after the committed plan "
                               "(see encounter_state.new_information_after_plan): update the differential, retrieve KG actions for them and "
                               "commit a superseding plan with plan_commit before case_finalize")
        if ev.type == EventType.case_finalized and not has_plan:
            raise InvalidEvent("case_finalize requires a committed prospective plan first (plan_commit); a deferred, escalated or "
                               "no_kg_supported_plan commitment is acceptable when its limitations are stated")
        if ev.type == EventType.closure and not (state and state.finalized):
            raise InvalidEvent("closure requires case_finalize first: finalization records information exhaustion and the readiness "
                               "snapshot separately from closing the encounter")

    def append_event(self, patient_id: str, encounter_id: str, event: EventInput,
                     code_version: Optional[str] = None) -> Event:
        with self._tx() as c:
            enc = self.get_encounter(patient_id, encounter_id)
            return self._append_locked(c, enc, event, code_version)

    def list_events(self, patient_id: str, encounter_id: str, since_seq: int = 0) -> list[Event]:
        self.get_encounter(patient_id, encounter_id)
        return self._events_locked(self._conn, encounter_id, since_seq)

    def get_state(self, patient_id: str, encounter_id: str) -> DerivedState:
        self.get_encounter(patient_id, encounter_id)
        r = self._conn.execute("SELECT state_json FROM derived_state WHERE encounter_id=?", (encounter_id,)).fetchone()
        if r is None:
            return self.rebuild_state(patient_id, encounter_id)
        return DerivedState.model_validate(json.loads(r["state_json"]))

    def rebuild_state(self, patient_id: str, encounter_id: str) -> DerivedState:
        enc = self.get_encounter(patient_id, encounter_id)
        return derive_state(enc, self._events_locked(self._conn, encounter_id))

    def all_encounter_ids(self) -> list[tuple[str, str]]:
        return [(r["patient_id"], r["encounter_id"]) for r in self._conn.execute("SELECT patient_id, encounter_id FROM encounter")]

    def export_bundle(self, patient_id: str, encounter_id: str) -> dict[str, Any]:
        enc = self.get_encounter(patient_id, encounter_id)
        pat = self.get_patient(patient_id)
        events = self.list_events(patient_id, encounter_id)
        state = self.get_state(patient_id, encounter_id)
        return {
            "bundle_version": 1,
            "store_schema_version": self.schema_version(),
            "exported_at": utcnow().isoformat(),
            "patient": pat.model_dump(mode="json"),
            "encounter": enc.model_dump(mode="json"),
            "events": [e.model_dump(mode="json") for e in events],
            "derived_state": state.model_dump(mode="json"),
            "patient_history": [h.model_dump(mode="json") for h in self.patient_history(patient_id)],
        }

    # ------------------------------------------------------------- review queue
    def add_review_item(self, item: ReviewQueueItem) -> ReviewQueueItem:
        with self._tx() as c:
            c.execute("INSERT INTO review_queue VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                      (item.item_id, item.created_at.isoformat(), item.source_document, item.source_location,
                       item.subject, item.relationship, item.object, _j(item.normalized_ids), item.extraction_method,
                       item.review_status, item.reviewer, item.approved_at.isoformat() if item.approved_at else None,
                       item.target_kg_version))
        return item

    def list_review_items(self, status: Optional[str] = None) -> list[ReviewQueueItem]:
        q = "SELECT * FROM review_queue" + (" WHERE review_status=?" if status else "") + " ORDER BY created_at"
        rows = self._conn.execute(q, (status,) if status else ()).fetchall()
        return [ReviewQueueItem(item_id=r["item_id"], created_at=datetime.fromisoformat(r["created_at"]),
                                source_document=r["source_document"], source_location=r["source_location"],
                                subject=r["subject"], relationship=r["relationship"], object=r["object"],
                                normalized_ids=json.loads(r["normalized_ids_json"]),
                                extraction_method=r["extraction_method"], review_status=r["review_status"],
                                reviewer=r["reviewer"],
                                approved_at=datetime.fromisoformat(r["approved_at"]) if r["approved_at"] else None,
                                target_kg_version=r["target_kg_version"]) for r in rows]

    # ------------------------------------------------------------- telemetry sink
    def record_query(self, rec: QueryRecord) -> None:
        with self._tx() as c:
            c.execute("INSERT OR REPLACE INTO telemetry_query VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                      (rec.query_id, rec.run_id, rec.encounter_id, rec.name, rec.cypher, _j(redact_params(rec.params)),
                       rec.started_at, rec.duration_ms, rec.rows, int(rec.truncated), rec.error, rec.category))

    def record_tool_call(self, call_id: str, tool: str, started_at: float, duration_ms: float, ok: bool,
                         error: Optional[str], run_id: Optional[str], encounter_id: Optional[str], arg_keys: list[str],
                         channel: Optional[str] = None) -> None:
        with self._tx() as c:
            c.execute("INSERT OR REPLACE INTO telemetry_tool VALUES (?,?,?,?,?,?,?,?,?,?)",
                      (call_id, run_id, encounter_id, tool, started_at, duration_ms, int(ok), error, ",".join(arg_keys), channel))

    def telemetry_summary(self, run_id: Optional[str] = None) -> dict[str, Any]:
        """Counts by query category and by tool channel; preserves run/encounter association."""
        qw, tw = ("WHERE run_id=?", (run_id,)) if run_id else ("", ())
        by_cat = {r[0]: r[1] for r in self._conn.execute(f"SELECT category, count(*) FROM telemetry_query {qw} GROUP BY category", tw)}
        enc_q = self._conn.execute(f"SELECT count(*) FROM telemetry_query {qw} {'AND' if qw else 'WHERE'} encounter_id IS NOT NULL", tw).fetchone()[0]
        by_chan = {r[0] or "unknown": r[1] for r in self._conn.execute(f"SELECT channel, count(*) FROM telemetry_tool {qw} GROUP BY channel", tw)}
        tools_ok = self._conn.execute(f"SELECT sum(ok), count(*) FROM telemetry_tool {qw}", tw).fetchone()
        return {"neo4j_queries_by_category": by_cat, "neo4j_queries_with_encounter": enc_q,
                "tool_calls_by_channel": by_chan, "tool_calls_ok": tools_ok[0] or 0, "tool_calls_total": tools_ok[1] or 0}

    def tool_telemetry(self, run_id: Optional[str] = None) -> list[dict[str, Any]]:
        q = "SELECT * FROM telemetry_tool" + (" WHERE run_id=?" if run_id else "") + " ORDER BY started_at"
        return [dict(r) for r in self._conn.execute(q, (run_id,) if run_id else ())]

    def query_telemetry(self, run_id: Optional[str] = None) -> list[dict[str, Any]]:
        q = "SELECT * FROM telemetry_query" + (" WHERE run_id=?" if run_id else "") + " ORDER BY started_at"
        return [dict(r) for r in self._conn.execute(q, (run_id,) if run_id else ())]
