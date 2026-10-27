# Persistence decision: SQLite (WAL) over JSON files

Decision: implement the `Store` interface with **SQLite** (`src/cdss/store/sqlite_store.py`). JSON files were
rejected against the specification's criteria:

| Criterion | SQLite (chosen) | JSON files |
|---|---|---|
| Schema validation | pydantic models validate every payload before insert | possible, but nothing prevents a hand-edited file from drifting |
| Stable ids | UUID-based ids, primary keys | possible |
| Atomic writes | `BEGIN IMMEDIATE` … `COMMIT`; WAL journal | requires temp-file + rename per write and is not atomic across two files (events + cached state) |
| Concurrency across simultaneous encounters | single-writer transactions with `busy_timeout`; tested with three concurrent writers | file locks are platform-dependent and easy to bypass |
| Schema versioning + migration | `schema_migrations` table, ordered migration list | ad hoc |
| Recoverable errors | transaction rollback on any exception; no partial event | partial writes possible |
| Full event replay | `event` table ordered by `(encounter_id, seq)`, `UNIQUE` constraint | possible |
| Encounter isolation | every access requires `(patient_id, encounter_id)`; ownership checked in one place | relies on directory discipline |
| Deterministic reconstruction | `derive_state` is a pure function; `scripts/replay.py` asserts cached == rebuilt | same function could be used |

Additional properties of the implementation:
- The cached `derived_state` row is rewritten inside the same transaction as the appended event, so cache and log cannot diverge.
- Append-only: there is no UPDATE or DELETE path for `event`. Corrections are new events that supersede earlier ones.
- `encounter.closed_at` is set only by a `closure` event; after closure no event is accepted.
- A `telemetry_query` table stores every Neo4j query issued through the adapter (name, text, redacted params, duration, rows, truncation, error, run/encounter ids) for benchmark reporting.
- Export: `export_bundle()` returns one JSON document (patient, encounter, events, derived state, patient history, store schema version) for the harness.
