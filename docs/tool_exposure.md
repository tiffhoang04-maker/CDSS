# Tool exposure tiers (draft, see config/tool_exposure.yaml)

| Tier | Audience | Contents |
|---|---|---|
| `clinical_llm` | the evaluated LLM in the enhanced arm | patient/encounter/obs/resolve/kg/action/dx/rx/workflow/audit tools (30 registered in the current build incl. `kg.cypher`; Step 5 tools listed but not yet implemented) |
| `admin` | operator / maintainer | intake schema management, curation queue, meta tools |
| `harness` | benchmark controller | raw event listing, bundle export, query telemetry |
| `internal` | library only | replay, snapshot |

Rules:
- The Floor arm receives no clinical KG tools (no `kg.*`, no `resolve.*`).
- Publishing the clinical registry requires the configs in `config/` to leave `draft_pending_approval`.
- Tool count is not tuned for benchmark metrics. Both MCP-call counts and Neo4j query counts (`telemetry_query`) are logged.
- `kg.cypher` is enabled (`server.yaml: dynamic_cypher.enabled=true`, 2026-10-27) and registers only while the server runs on the verified read-only account; see `docs/cypher_security_plan.md`.
