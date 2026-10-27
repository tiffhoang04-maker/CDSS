"""KG read interface used by the domain services, with a Neo4j implementation.

Services never issue Cypher directly; they call these primitives. A fixture-backed
implementation (tests/fixtures) implements the same protocol for unit tests.
Node references ("refs") are: `identifier` if present, else `hpo_id` (phenotypes),
else `name:<normalized name>`."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterable, Optional, Protocol, runtime_checkable

from .adapter import KGAdapter
from .normalize import normalize_name
from .schema import ACTION_TARGET_RELS, RESOURCE_RELS


@dataclass
class NodeRec:
    ref: str
    labels: list[str]
    props: dict[str, Any]
    element_id: Optional[str] = None

    @property
    def name(self) -> str:
        return str(self.props.get("name", ""))

    @property
    def identifier(self) -> Optional[str]:
        return self.props.get("identifier")


def make_ref(labels: Iterable[str], props: dict) -> str:
    if props.get("identifier"):
        return str(props["identifier"])
    if props.get("hpo_id"):
        return str(props["hpo_id"])
    return "name:" + normalize_name(props.get("name"))


def node_from_row(row: dict) -> NodeRec:
    props = row.get("props") or {}
    return NodeRec(make_ref(row.get("labels") or [], props), sorted(row.get("labels") or []), props, row.get("element_id"))


@dataclass
class Edge:
    src: NodeRec
    rel_type: str
    dst: NodeRec
    props: dict[str, Any] = field(default_factory=dict)


@runtime_checkable
class KGReader(Protocol):
    def get_nodes(self, refs: list[str]) -> dict[str, NodeRec]: ...
    def ancestors(self, disease_ref: str, max_depth: int = 4) -> list[tuple[NodeRec, int]]: ...
    def children(self, disease_ref: str) -> list[NodeRec]: ...
    def conditions_of(self, disease_ref: str) -> list[NodeRec]: ...
    def phenotypes_of(self, ref: str) -> list[Edge]: ...
    def actions_targeting(self, target_refs: list[str], rel_types: list[str]) -> list[Edge]: ...
    def action_targets(self, action_refs: list[str], rel_types: list[str]) -> list[Edge]: ...
    def resources_for_actions(self, action_refs: list[str]) -> list[Edge]: ...
    def contains_members(self, action_refs: list[str]) -> list[Edge]: ...
    def category_members(self, resource_refs: list[str]) -> list[Edge]: ...
    def component_parents(self, resource_refs: list[str]) -> list[Edge]: ...
    def drug_edges_to(self, target_refs: list[str]) -> list[Edge]: ...
    def diseases_for_phenotypes(self, pheno_refs: list[str], scope_refs: Optional[list[str]]) -> list[Edge]: ...
    def name_index(self, label: str) -> list[NodeRec]: ...
    def gap_reports(self, condition_ref: str) -> list[NodeRec]: ...
    def condition_mappings(self, condition_ref: str) -> list[Edge]: ...
    def etiologies(self) -> list[NodeRec]: ...
    def rel_patterns(self) -> list[dict]: ...
    def property_keys(self, label: str) -> list[str]: ...


# --------------------------------------------------------------------- Neo4j implementation

_REF_MATCH = "(n.identifier = ref OR n.hpo_id = ref OR ('name:' + toLower(n.name)) = ref)"
_NODE = "elementId(n) AS element_id, labels(n) AS labels, properties(n) AS props"


def _edge_rows_to_edges(rows: list[dict]) -> list[Edge]:
    return [Edge(node_from_row(r["src"]), r["rel_type"], node_from_row(r["dst"]), r.get("rel_props") or {}) for r in rows]


_EDGE_RET = ("{element_id: elementId(a), labels: labels(a), props: properties(a)} AS src, type(r) AS rel_type, "
             "properties(r) AS rel_props, {element_id: elementId(b), labels: labels(b), props: properties(b)} AS dst")


class Neo4jKGReader:
    """All queries parameterized; executed through the adapter (READ_ACCESS, logged)."""

    Q = {
        "get_nodes": f"UNWIND $refs AS ref MATCH (n) WHERE {_REF_MATCH} RETURN ref, {_NODE}",
        "ancestors": ("MATCH (d) WHERE d.identifier = $ref MATCH p=(d)-[:ISA_DiD*1..%d]->(n:Disease) "
                      "RETURN DISTINCT length(p) AS depth, " + _NODE + " ORDER BY depth"),
        "children": "MATCH (n:Disease)-[:ISA_DiD]->(d) WHERE d.identifier = $ref RETURN " + _NODE,
        "conditions_of": "MATCH (d)-[:CAN_MANIFEST_AS_DmC]->(n:Condition) WHERE d.identifier = $ref RETURN " + _NODE,
        "phenotypes_of": ("MATCH (a)-[r:HAS_PHENOTYPE|PRESENTS_DpS]->(b) WHERE a.identifier = $ref RETURN " + _EDGE_RET),
        "actions_targeting": ("UNWIND $refs AS ref MATCH (b) WHERE (b.identifier = ref OR b.hpo_id = ref OR "
                              "('name:' + toLower(b.name)) = ref) MATCH (a:Action)-[r]->(b) WHERE type(r) IN $rels "
                              "RETURN " + _EDGE_RET),
        "action_targets": ("UNWIND $refs AS ref MATCH (a:Action {identifier: ref})-[r]->(b) WHERE type(r) IN $rels "
                           "RETURN " + _EDGE_RET),
        "resources_for_actions": ("UNWIND $refs AS ref MATCH (a:Action {identifier: ref})-[r]->(b:MedKit) "
                                  "WHERE type(r) IN $rels RETURN " + _EDGE_RET),
        "contains_members": ("UNWIND $refs AS ref MATCH (a:Action {identifier: ref})-[r:CONTAINS_AcA]->(b:Action) "
                             "RETURN " + _EDGE_RET),
        "category_members": ("UNWIND $refs AS ref MATCH (a:MedKit {identifier: ref})-[r:INCLUDES_MKiMK]->(b:MedKit) "
                             "RETURN " + _EDGE_RET),
        "component_parents": ("UNWIND $refs AS ref MATCH (a:MedKit)-[r:CONTAINS_MKcMK]->(b:MedKit {identifier: ref}) "
                              "RETURN " + _EDGE_RET),
        "drug_edges_to": ("UNWIND $refs AS ref MATCH (b {identifier: ref}) "
                          "MATCH (a:Drug)-[r:INDICATED_FOR|OFF_LABEL_FOR|CONTRAINDICATED_FOR]->(b) RETURN " + _EDGE_RET),
        "diseases_for_phenotypes": ("UNWIND $refs AS ref MATCH (b) WHERE (b:Phenotype OR b:Symptom) AND "
                                    "(b.identifier = ref OR b.hpo_id = ref OR ('name:' + toLower(b.name)) = ref) "
                                    "MATCH (a:Disease)-[r:HAS_PHENOTYPE|PRESENTS_DpS]->(b) "
                                    "WHERE $scope IS NULL OR a.identifier IN $scope OR a.etiology_class IS NOT NULL "
                                    "RETURN " + _EDGE_RET),
        "name_index": ("MATCH (n) WHERE $label IN labels(n) RETURN elementId(n) AS element_id, labels(n) AS labels, "
                       "{identifier: n.identifier, name: n.name, hpo_id: n.hpo_id, canonical_name: n.canonical_name, "
                       "generic_name: n.generic_name, resource_type: n.resource_type, etiology_class: n.etiology_class, "
                       "mondo_id: n.mondo_id, in_medkit: n.in_medkit} AS props"),
        "gap_reports": "MATCH (c:Condition {identifier: $ref})-[:HAS_ChGR]->(n:GapReport) RETURN " + _NODE,
        "condition_mappings": ("MATCH (a:Condition {identifier: $ref})-[r:MAPSTO_CmD|MAPSTO_CmS]->(b) RETURN " + _EDGE_RET),
        "etiologies": "MATCH (n:Disease) WHERE n.etiology_class IS NOT NULL RETURN " + _NODE + " ORDER BY n.name",
        "rel_patterns": ("MATCH (a)-[r]->(b) RETURN type(r) AS rel_type, labels(a) AS src_labels, labels(b) AS dst_labels, "
                         "count(*) AS count ORDER BY rel_type, count DESC"),
        "property_keys": "MATCH (n) WHERE $label IN labels(n) UNWIND keys(n) AS k RETURN DISTINCT k ORDER BY k",
    }

    def __init__(self, adapter: KGAdapter, isa_max_depth: int = 4) -> None:
        self.adapter = adapter
        self.isa_max_depth = isa_max_depth
        self._q_ancestors = self.Q["ancestors"] % isa_max_depth

    def _run(self, name: str, cypher: str, **params) -> list[dict]:
        rows, _ = self.adapter._execute(f"reader.{name}", cypher, params, max_rows=10_000)
        return rows

    def _lower_refs(self, refs: list[str]) -> list[str]:
        return [r.lower() if r.startswith("name:") else r for r in refs]

    def get_nodes(self, refs):
        out: dict[str, NodeRec] = {}
        for r in self._run("get_nodes", self.Q["get_nodes"], refs=self._lower_refs(list(refs))):
            out[r["ref"]] = node_from_row(r)
        return out

    def ancestors(self, disease_ref, max_depth=4):
        return [(node_from_row(r), r["depth"]) for r in self._run("ancestors", self._q_ancestors, ref=disease_ref)]

    def children(self, disease_ref):
        return [node_from_row(r) for r in self._run("children", self.Q["children"], ref=disease_ref)]

    def conditions_of(self, disease_ref):
        return [node_from_row(r) for r in self._run("conditions_of", self.Q["conditions_of"], ref=disease_ref)]

    def phenotypes_of(self, ref):
        return _edge_rows_to_edges(self._run("phenotypes_of", self.Q["phenotypes_of"], ref=ref))

    def actions_targeting(self, target_refs, rel_types):
        return _edge_rows_to_edges(self._run("actions_targeting", self.Q["actions_targeting"],
                                             refs=self._lower_refs(list(target_refs)), rels=list(rel_types)))

    def action_targets(self, action_refs, rel_types):
        return _edge_rows_to_edges(self._run("action_targets", self.Q["action_targets"], refs=list(action_refs),
                                             rels=list(rel_types)))

    def resources_for_actions(self, action_refs):
        return _edge_rows_to_edges(self._run("resources_for_actions", self.Q["resources_for_actions"],
                                             refs=list(action_refs), rels=list(RESOURCE_RELS)))

    def contains_members(self, action_refs):
        return _edge_rows_to_edges(self._run("contains_members", self.Q["contains_members"], refs=list(action_refs)))

    def category_members(self, resource_refs):
        return _edge_rows_to_edges(self._run("category_members", self.Q["category_members"], refs=list(resource_refs)))

    def component_parents(self, resource_refs):
        return _edge_rows_to_edges(self._run("component_parents", self.Q["component_parents"], refs=list(resource_refs)))

    def drug_edges_to(self, target_refs):
        return _edge_rows_to_edges(self._run("drug_edges_to", self.Q["drug_edges_to"], refs=list(target_refs)))

    def diseases_for_phenotypes(self, pheno_refs, scope_refs):
        return _edge_rows_to_edges(self._run("diseases_for_phenotypes", self.Q["diseases_for_phenotypes"],
                                             refs=self._lower_refs(list(pheno_refs)), scope=scope_refs))

    def name_index(self, label):
        return [node_from_row(r) for r in self._run("name_index", self.Q["name_index"], label=label)]

    def gap_reports(self, condition_ref):
        return [node_from_row(r) for r in self._run("gap_reports", self.Q["gap_reports"], ref=condition_ref)]

    def condition_mappings(self, condition_ref):
        return _edge_rows_to_edges(self._run("condition_mappings", self.Q["condition_mappings"], ref=condition_ref))

    def etiologies(self):
        return [node_from_row(r) for r in self._run("etiologies", self.Q["etiologies"])]

    def rel_patterns(self):
        return self._run("rel_patterns", self.Q["rel_patterns"])

    def property_keys(self, label):
        return [r["k"] for r in self._run("property_keys", self.Q["property_keys"], label=label)]


class FixtureKGReader:
    """In-memory graph for unit tests. Built from {nodes:[{labels,props}], edges:[{src,type,dst,props}]} where
    src/dst are refs (identifier | hpo_id | name:<lower name>)."""

    def __init__(self, data: dict) -> None:
        self.nodes: dict[str, NodeRec] = {}
        for n in data["nodes"]:
            rec = NodeRec(make_ref(n["labels"], n["props"]), sorted(n["labels"]), n["props"], n.get("element_id"))
            self.nodes[rec.ref] = rec
        self.edges: list[Edge] = [Edge(self.nodes[e["src"]], e["type"], self.nodes[e["dst"]], e.get("props") or {})
                                  for e in data["edges"]]

    def _norm(self, ref: str) -> str:
        return ref.lower() if ref.startswith("name:") else ref

    def get_nodes(self, refs):
        return {r: self.nodes[self._norm(r)] for r in refs if self._norm(r) in self.nodes}

    def ancestors(self, disease_ref, max_depth=4):
        out, frontier, depth, seen = [], [disease_ref], 0, set()
        while frontier and depth < max_depth:
            depth += 1
            nxt = []
            for f in frontier:
                for e in self.edges:
                    if e.rel_type == "ISA_DiD" and e.src.ref == f and e.dst.ref not in seen:
                        seen.add(e.dst.ref); out.append((e.dst, depth)); nxt.append(e.dst.ref)
            frontier = nxt
        return out

    def children(self, disease_ref):
        return [e.src for e in self.edges if e.rel_type == "ISA_DiD" and e.dst.ref == disease_ref]

    def conditions_of(self, disease_ref):
        return [e.dst for e in self.edges if e.rel_type == "CAN_MANIFEST_AS_DmC" and e.src.ref == disease_ref]

    def phenotypes_of(self, ref):
        return [e for e in self.edges if e.rel_type in ("HAS_PHENOTYPE", "PRESENTS_DpS") and e.src.ref == ref]

    def actions_targeting(self, target_refs, rel_types):
        t = {self._norm(r) for r in target_refs}
        return [e for e in self.edges if e.rel_type in rel_types and e.dst.ref in t and "Action" in e.src.labels]

    def action_targets(self, action_refs, rel_types):
        return [e for e in self.edges if e.rel_type in rel_types and e.src.ref in set(action_refs)]

    def resources_for_actions(self, action_refs):
        return [e for e in self.edges if e.rel_type in RESOURCE_RELS and e.src.ref in set(action_refs) and "MedKit" in e.dst.labels]

    def contains_members(self, action_refs):
        return [e for e in self.edges if e.rel_type == "CONTAINS_AcA" and e.src.ref in set(action_refs) and "Action" in e.dst.labels]

    def category_members(self, resource_refs):
        return [e for e in self.edges if e.rel_type == "INCLUDES_MKiMK" and e.src.ref in set(resource_refs)]

    def component_parents(self, resource_refs):
        return [e for e in self.edges if e.rel_type == "CONTAINS_MKcMK" and e.dst.ref in set(resource_refs)]

    def drug_edges_to(self, target_refs):
        return [e for e in self.edges if e.rel_type in ("INDICATED_FOR", "OFF_LABEL_FOR", "CONTRAINDICATED_FOR")
                and e.dst.ref in set(target_refs)]

    def diseases_for_phenotypes(self, pheno_refs, scope_refs):
        p = {self._norm(r) for r in pheno_refs}
        out = []
        for e in self.edges:
            if e.rel_type in ("HAS_PHENOTYPE", "PRESENTS_DpS") and e.dst.ref in p and "Disease" in e.src.labels:
                if scope_refs is None or e.src.ref in scope_refs or e.src.props.get("etiology_class"):
                    out.append(e)
        return out

    def name_index(self, label):
        return [n for n in self.nodes.values() if label in n.labels]

    def gap_reports(self, condition_ref):
        return [e.dst for e in self.edges if e.rel_type == "HAS_ChGR" and e.src.ref == condition_ref]

    def condition_mappings(self, condition_ref):
        return [e for e in self.edges if e.rel_type in ("MAPSTO_CmD", "MAPSTO_CmS") and e.src.ref == condition_ref]

    def etiologies(self):
        return [n for n in self.nodes.values() if "Disease" in n.labels and n.props.get("etiology_class")]

    def rel_patterns(self):
        agg: dict[tuple, int] = {}
        for e in self.edges:
            k = (e.rel_type, tuple(e.src.labels), tuple(e.dst.labels))
            agg[k] = agg.get(k, 0) + 1
        return [{"rel_type": k[0], "src_labels": list(k[1]), "dst_labels": list(k[2]), "count": v} for k, v in sorted(agg.items())]

    def property_keys(self, label):
        keys = set()
        for n in self.nodes.values():
            if label in n.labels:
                keys.update(n.props)
        return sorted(keys)
