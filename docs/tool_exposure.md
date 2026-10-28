# Tool exposure tiers (Step 5 implementation pending review; see config/tool_exposure.yaml)

| Tier | Audience | Contents |
|---|---|---|
| `clinical_llm` | the evaluated LLM in the enhanced arm | patient/encounter/obs/resolve/kg/action/dx/rx/workflow/audit tools; Step 5 adds coverage, advisory readiness and treatment proposals, but no administration capability |
| `admin` | operator / maintainer | intake schema management, curation queue, meta tools |
| `harness` | benchmark controller | raw event listing, bundle export, query telemetry |
| `trusted_harness` | separately launched synthetic event source | `rx.record_administration` only; cannot be combined with `clinical_llm` in one registry/process |
| `internal` | library only | replay, snapshot |

Rules:
- The Floor arm receives no clinical KG tools (no `kg.*`, no `resolve.*`).
- Publishing the clinical registry requires the configs in `config/` to leave `draft_pending_approval`.
- Tool count is not tuned for benchmark metrics. Both MCP-call counts and Neo4j query counts (`telemetry_query`) are logged.
- `kg.cypher` is enabled (`server.yaml: dynamic_cypher.enabled=true`, 2026-10-27) and registers only while the server runs on the verified read-only account; see `docs/cypher_security_plan.md`.
- Every argument supplied through a model-facing call is untrusted. Source, authorization, operator and tier strings never establish permission to record administration.
- The trusted administration entry point is selected only at server startup with `--tiers trusted_harness`; the server refuses a registry containing both that tier and `clinical_llm`.
