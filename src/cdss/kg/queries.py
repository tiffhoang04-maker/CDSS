"""Named, parameterized, read-only Cypher. One function/constant per query.

Step 2 scope: metadata, self-test, identifier lookup, snapshot export. Clinical
retrieval queries (Step 4) will be added here after configuration approval. No
query in this module may contain a write clause; the guard test enforces that."""
from __future__ import annotations

GRAPH_COUNTS = "MATCH (n) WITH count(n) AS nodes MATCH ()-[r]->() RETURN nodes, count(r) AS rels"

LABEL_COUNTS = "MATCH (n) UNWIND labels(n) AS label RETURN label, count(*) AS c ORDER BY label"

LABEL_COMBINATIONS = "MATCH (n) RETURN labels(n) AS labels, count(*) AS c ORDER BY c DESC, labels"

REL_TYPE_COUNTS = "MATCH ()-[r]->() RETURN type(r) AS t, count(*) AS c ORDER BY t"

REL_PATTERN_COUNTS = (
    "MATCH (a)-[r]->(b) RETURN type(r) AS t, labels(a) AS src, labels(b) AS dst, count(*) AS c "
    "ORDER BY t, c DESC"
)

PROPERTY_KEYS_FOR_LABEL = (
    "MATCH (n) WHERE $label IN labels(n) UNWIND keys(n) AS k RETURN k, count(*) AS c ORDER BY k"
)

REL_PROPERTY_KEYS = "MATCH ()-[r]->() UNWIND keys(r) AS k RETURN type(r) AS t, k, count(*) AS c ORDER BY t, k"

NODE_BY_IDENTIFIER = (
    "MATCH (n {identifier: $identifier}) RETURN elementId(n) AS element_id, labels(n) AS labels, "
    "properties(n) AS props LIMIT 2"
)

NODES_BY_IDENTIFIERS = (
    "UNWIND $identifiers AS id MATCH (n {identifier: id}) "
    "RETURN id AS identifier, elementId(n) AS element_id, labels(n) AS labels, properties(n) AS props"
)

ETIOLOGY_NODES = (
    "MATCH (d:Disease) WHERE d.etiology_class IS NOT NULL "
    "RETURN d.identifier AS identifier, d.name AS name, d.mondo_id AS mondo_id, "
    "d.etiology_class AS etiology_class ORDER BY d.name"
)

# Deterministic snapshot export (restorable, checksummed at benchmark freeze).
SNAPSHOT_NODES = (
    "MATCH (n) RETURN elementId(n) AS element_id, labels(n) AS labels, properties(n) AS props"
)
SNAPSHOT_RELS = (
    "MATCH (a)-[r]->(b) RETURN elementId(r) AS element_id, type(r) AS type, "
    "elementId(a) AS start_id, elementId(b) AS end_id, properties(r) AS props"
)

NAMED_QUERIES: dict[str, str] = {
    "graph_counts": GRAPH_COUNTS,
    "label_counts": LABEL_COUNTS,
    "label_combinations": LABEL_COMBINATIONS,
    "rel_type_counts": REL_TYPE_COUNTS,
    "rel_pattern_counts": REL_PATTERN_COUNTS,
    "property_keys_for_label": PROPERTY_KEYS_FOR_LABEL,
    "rel_property_keys": REL_PROPERTY_KEYS,
    "node_by_identifier": NODE_BY_IDENTIFIER,
    "nodes_by_identifiers": NODES_BY_IDENTIFIERS,
    "etiology_nodes": ETIOLOGY_NODES,
    "snapshot_nodes": SNAPSHOT_NODES,
    "snapshot_rels": SNAPSHOT_RELS,
}
