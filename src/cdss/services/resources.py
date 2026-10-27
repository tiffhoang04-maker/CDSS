"""Resource resolution for actions: four edge types, option groups, condition contexts,
category expansion, literature occurrences, provenance notes. Never availability."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional

from ..kg.normalize import (clean_list, mask_case_refs, normalize_name, provenance_layer, provenance_note,
                            split_pipe)
from ..kg.property_policy import PropertyPolicy, Tier
from ..kg.reader import Edge, KGReader, NodeRec

LITERATURE_FIELDS = ("literature_route_of_use", "literature_formulation", "literature_dose", "literature_frequency",
                     "literature_duration", "literature_strength_volume")
LITERATURE_NOTE = ("Literature-derived observations from published cases (positionally aligned per occurrence). "
                   "Not validated prescribing instructions; a treatment documented in one case is not a general "
                   "recommendation.")
COMBINATION_NOTE = ("Shares a name/active ingredient with an original ExMC kit item; distinct formulation. "
                    "Not clinically interchangeable.")
PIPE_PROPS = ("route_of_use", "formulation", "strength_volume")


def _normalize_props(props: dict) -> dict:
    out = {}
    for k, v in props.items():
        if k in LITERATURE_FIELDS:
            continue  # exposed as aligned occurrences instead
        if isinstance(v, list):
            out[k] = clean_list(v)
        elif k in PIPE_PROPS and isinstance(v, str) and "|" in v:
            out[k] = split_pipe(v)
        else:
            out[k] = v
    return mask_case_refs(out)


def literature_occurrences(props: dict) -> Optional[list[dict]]:
    if not any(props.get(f) is not None for f in LITERATURE_FIELDS):
        return None
    cols = {f: clean_list(props.get(f)) for f in LITERATURE_FIELDS}
    n = max(len(c) for c in cols.values())
    occ = []
    for i in range(n):
        occ.append({f.replace("literature_", ""): (cols[f][i] if i < len(cols[f]) else None) for f in LITERATURE_FIELDS})
    return mask_case_refs(occ)


@dataclass
class ResourceView:
    ref: str
    name: str
    resource_type: Optional[str]
    labels: list[str]
    provenance_layer: str
    in_medkit: Optional[bool]
    provenance_note: Optional[str]
    is_category: bool
    properties: dict[str, Any]
    literature_occurrences: Optional[list[dict]] = None
    literature_note: Optional[str] = None
    category_members: list[dict] = field(default_factory=list)
    original_kit_relations: list[dict] = field(default_factory=list)
    resource_availability: str = "unknown"
    edge: dict[str, Any] = field(default_factory=dict)   # normalized edge props (route/formulation/strength/context)

    def to_dict(self) -> dict:
        d = self.__dict__.copy()
        return d


@dataclass
class ResourceGroups:
    required: list[ResourceView] = field(default_factory=list)
    one_of: dict[str, list[ResourceView]] = field(default_factory=dict)
    options: dict[str, list[ResourceView]] = field(default_factory=dict)
    conditional: list[ResourceView] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {"required": [r.to_dict() for r in self.required],
                "one_of": {g: [r.to_dict() for r in rs] for g, rs in self.one_of.items()},
                "options": {g: [r.to_dict() for r in rs] for g, rs in self.options.items()},
                "conditional": [r.to_dict() for r in self.conditional],
                "semantics": {"required": "prerequisite; availability unknown unless documented",
                              "one_of": "at least one per option_group satisfies the requirement",
                              "options": "KG-supported options; option != selection or availability",
                              "conditional": "needed only under condition_context"}}

    def all_resources(self) -> list[ResourceView]:
        out = list(self.required) + list(self.conditional)
        for rs in self.one_of.values():
            out.extend(rs)
        for rs in self.options.values():
            out.extend(rs)
        return out


def _edge_props(props: dict, policy: PropertyPolicy, rel_type: str) -> dict:
    clinical = policy.filter_rel_props(rel_type, props, Tier.CLINICAL)
    out = {}
    for k, v in clinical.items():
        out[k] = split_pipe(v) if k in PIPE_PROPS and isinstance(v, str) else v
    prov = policy.filter_rel_props(rel_type, props, Tier.PROVENANCE)
    prov = {k: v for k, v in prov.items() if k not in clinical}
    if prov:
        out["_provenance"] = prov
    return mask_case_refs(out)


class ResourceResolver:
    def __init__(self, reader: KGReader, policy: PropertyPolicy) -> None:
        self.reader = reader
        self.policy = policy
        self._medkit_by_name: Optional[dict[str, list[NodeRec]]] = None

    def _original_kit_name_map(self) -> dict[str, list[NodeRec]]:
        if self._medkit_by_name is None:
            m: dict[str, list[NodeRec]] = {}
            for n in self.reader.name_index("MedKit"):
                if n.props.get("in_medkit") is True:
                    m.setdefault(normalize_name(n.name), []).append(n)
            self._medkit_by_name = m
        return self._medkit_by_name

    def describe(self, node: NodeRec, members: list[Edge], parents: list[Edge], edge: Optional[Edge] = None) -> ResourceView:
        props = node.props
        clinical = self.policy.filter_node_props(node.labels, props, Tier.CLINICAL)
        view = ResourceView(
            ref=node.ref, name=node.name, resource_type=props.get("resource_type"), labels=node.labels,
            provenance_layer=provenance_layer(node.identifier), in_medkit=props.get("in_medkit") if isinstance(props.get("in_medkit"), bool) else None,
            provenance_note=provenance_note(props), is_category=bool(props.get("is_category")),
            properties=_normalize_props(clinical),
            literature_occurrences=literature_occurrences(clinical),
            edge=_edge_props(edge.props, self.policy, edge.rel_type) if edge else {},
        )
        if view.literature_occurrences:
            view.literature_note = LITERATURE_NOTE
        view.category_members = [{"ref": e.dst.ref, "name": e.dst.name, "resource_type": e.dst.props.get("resource_type"),
                                  "in_medkit": e.dst.props.get("in_medkit")} for e in members if e.src.ref == node.ref]
        if view.is_category and view.category_members:
            view.properties["category_note"] = ("Grouping/category node; members are listed. Members may be accessories "
                                                "rather than the instrument itself.")
        for e in parents:
            if e.dst.ref == node.ref:
                view.original_kit_relations.append({"ref": e.src.ref, "name": e.src.name, "relationship": "component_of",
                                                    "route_of_use": clean_list(e.src.props.get("route_of_use")),
                                                    "note": "This node is a component of a combination product."})
        if view.in_medkit is False:
            for orig in self._original_kit_name_map().get(normalize_name(node.name), []):
                view.original_kit_relations.append({"ref": orig.ref, "name": orig.name, "relationship": "same_name_original_kit_item",
                                                    "resource_type": orig.props.get("resource_type"), "note": COMBINATION_NOTE})
        return view

    def for_actions(self, action_refs: list[str]) -> dict[str, ResourceGroups]:
        edges = self.reader.resources_for_actions(action_refs)
        res_refs = sorted({e.dst.ref for e in edges})
        members = self.reader.category_members(res_refs) if res_refs else []
        parents = self.reader.component_parents(res_refs) if res_refs else []
        out: dict[str, ResourceGroups] = {a: ResourceGroups() for a in action_refs}
        for e in sorted(edges, key=lambda e: (e.src.ref, e.rel_type, e.dst.name)):
            g = out.setdefault(e.src.ref, ResourceGroups())
            view = self.describe(e.dst, members, parents, e)
            grp = e.props.get("option_group") or "ungrouped"
            if e.rel_type == "REQUIRES_RESOURCE":
                g.required.append(view)
            elif e.rel_type == "REQUIRES_ONE_OF":
                g.one_of.setdefault(grp, []).append(view)
            elif e.rel_type == "HAS_RESOURCE_OPTION":
                g.options.setdefault(grp, []).append(view)
            elif e.rel_type == "CONDITIONAL_RESOURCE":
                g.conditional.append(view)
        return out
