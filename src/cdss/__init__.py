"""CDSS MCP server over the enhanced ExMC knowledge graph.

New implementation (2026-10). Layering:
  server/   MCP tools, resources, prompts            (Step 4+, not yet present)
  services/ pure domain interfaces and normalizers   (no I/O)
  kg/       read-only Neo4j adapter, Cypher, guard, fingerprint
  store/    SQLite event-sourced Patient/Encounter/Event store
  telemetry/ run context and query telemetry
"""
__version__ = "0.1.0a0"
