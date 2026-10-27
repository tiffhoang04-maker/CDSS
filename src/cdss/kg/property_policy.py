"""Allow-list of KG properties by label/relationship and exposure tier.

Loaded from config/kg_property_allowlist.yaml. Tiers:
  clinical   -> may appear in ordinary clinical tool responses
  provenance -> returned only inside provenance blocks (never in clinical data)
  internal   -> never returned to any client
Unknown properties are treated as `internal` (deny by default)."""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Iterable, Optional

import yaml


class Tier(str, Enum):
    CLINICAL = "clinical"
    PROVENANCE = "provenance"
    INTERNAL = "internal"


_ORDER = {Tier.CLINICAL: 0, Tier.PROVENANCE: 1, Tier.INTERNAL: 2}


@dataclass
class PropertyPolicy:
    node_props: dict[str, dict[str, Tier]] = field(default_factory=dict)   # label -> prop -> tier
    rel_props: dict[str, dict[str, Tier]] = field(default_factory=dict)    # rel type or "*" -> prop -> tier
    status: str = "draft"

    @staticmethod
    def from_yaml(path: Path) -> "PropertyPolicy":
        data = yaml.safe_load(Path(path).read_text()) or {}
        pol = PropertyPolicy(status=data.get("status", "draft"))
        for label, tiers in (data.get("nodes") or {}).items():
            pol.node_props[label] = {}
            for tier_name, props in (tiers or {}).items():
                for p in props or []:
                    pol.node_props[label][p] = Tier(tier_name)
        for rel, tiers in (data.get("relationships") or {}).items():
            pol.rel_props[rel] = {}
            for tier_name, props in (tiers or {}).items():
                for p in props or []:
                    pol.rel_props[rel][p] = Tier(tier_name)
        return pol

    def tier_for_node_prop(self, labels: Iterable[str], prop: str) -> Tier:
        """Most permissive tier granted by any of the node's labels; unknown -> internal."""
        best: Optional[Tier] = None
        for lbl in list(labels) + ["*"]:
            t = self.node_props.get(lbl, {}).get(prop)
            if t is not None and (best is None or _ORDER[t] < _ORDER[best]):
                best = t
        return best or Tier.INTERNAL

    def tier_for_rel_prop(self, rel_type: str, prop: str) -> Tier:
        t = self.rel_props.get(rel_type, {}).get(prop) or self.rel_props.get("*", {}).get(prop)
        return t or Tier.INTERNAL

    def filter_node_props(self, labels: Iterable[str], props: dict, tier: Tier = Tier.CLINICAL) -> dict:
        labels = list(labels)
        return {k: v for k, v in props.items() if _ORDER[self.tier_for_node_prop(labels, k)] <= _ORDER[tier]}

    def filter_rel_props(self, rel_type: str, props: dict, tier: Tier = Tier.CLINICAL) -> dict:
        return {k: v for k, v in props.items() if _ORDER[self.tier_for_rel_prop(rel_type, k)] <= _ORDER[tier]}

    def internal_property_names(self) -> frozenset[str]:
        names = set()
        for m in list(self.node_props.values()) + list(self.rel_props.values()):
            names.update(p for p, t in m.items() if t is Tier.INTERNAL)
        return frozenset(names)
