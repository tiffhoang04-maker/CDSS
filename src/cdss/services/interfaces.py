"""Service protocols for Step 4+. Defining them now fixes the seams between layers.
Implementations that touch the KG arrive only after configuration approval."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional, Protocol, runtime_checkable

from ..store.models import ProvenanceTier


@dataclass
class Provenance:
    tier: ProvenanceTier
    kg_fingerprint: Optional[str] = None
    query_ids: list[str] = field(default_factory=list)
    cypher: Optional[str] = None
    node_ids: list[str] = field(default_factory=list)
    event_ids: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


@dataclass
class ToolResponse:
    """Uniform envelope: {ok, data, warnings[], uncertainty_state?, provenance}."""
    ok: bool
    data: Any
    warnings: list[str] = field(default_factory=list)
    uncertainty_state: list[str] = field(default_factory=list)
    provenance: list[Provenance] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


@dataclass
class Candidate:
    identifier: Optional[str]
    name: str
    labels: list[str]
    score: float
    match_kind: str          # exact_identifier | exact_name | variant | lexical | alias
    matched: bool            # False when below threshold; never a confident nearest neighbour


@dataclass
class NormalizedDisease:
    identifier: str
    canonical_name: str
    mondo_id: Optional[str]
    etiology_class: Optional[str]
    matched_via: str         # identifier | mondo | alias | name


@runtime_checkable
class TermResolver(Protocol):
    def resolve(self, text: str, node_type: str, top_k: int = 5, threshold: float = 0.85) -> list[Candidate]: ...


@runtime_checkable
class DiseaseNormalizer(Protocol):
    def canonicalize(self, text_or_id: str) -> Optional[NormalizedDisease]: ...


@runtime_checkable
class PhenotypeResolver(Protocol):
    """Replaceable: current policy = KG-stored names and HPO ids only (your answer 2)."""
    def resolve(self, text_or_hp: str, top_k: int = 5, threshold: float = 0.85) -> list[Candidate]: ...


@runtime_checkable
class ProfileGate(Protocol):
    def check(self, profile: str, tool: str, context: dict[str, Any]) -> dict[str, Any]: ...
