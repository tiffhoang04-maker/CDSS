"""Lexical grounding over KG-stored names and identifiers. Never returns a nearest neighbour
as a confident match; ambiguity is surfaced, not resolved silently."""
from __future__ import annotations

import difflib
from dataclasses import asdict, dataclass, field
from typing import Optional

from ..kg.normalize import name_variants, normalize_identifier, normalize_name
from ..kg.reader import KGReader, NodeRec
from .aliases import AliasTable

LABEL_GROUPS = {
    "disease": ["Disease"], "phenotype": ["Phenotype", "Symptom"], "action": ["Action"],
    "resource": ["MedKit"], "condition": ["Condition"],
}
LABEL_GROUPS["any"] = ["Disease", "Phenotype", "Symptom", "Action", "MedKit", "Condition"]


@dataclass
class Candidate:
    ref: str
    name: str
    labels: list[str]
    score: float
    match_kind: str
    matched: bool
    ambiguous: bool = False
    extra: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class _Entry:
    node: NodeRec
    names: list[str]         # normalized variants
    tokens: set[str]


class TermIndex:
    def __init__(self, reader: KGReader, labels: Optional[list[str]] = None) -> None:
        self.reader = reader
        self.entries: dict[str, list[_Entry]] = {}
        self.by_id: dict[str, NodeRec] = {}
        for label in labels or LABEL_GROUPS["any"]:
            ents = []
            for n in reader.name_index(label):
                names = []
                for key in ("name", "canonical_name", "generic_name"):
                    if n.props.get(key):
                        names.extend(name_variants(str(n.props[key])))
                # Optional KG-authored lexical variants affect grounding only; they never create clinical facts.
                for key in ("aliases", "synonyms"):
                    raw = n.props.get(key)
                    values = raw if isinstance(raw, list) else str(raw).split("|") if raw else []
                    for value in values:
                        if str(value).strip():
                            names.extend(name_variants(str(value)))
                toks = set()
                for nm in names:
                    toks.update(t for t in nm.replace("/", " ").replace("(", " ").replace(")", " ").split() if len(t) > 1)
                ents.append(_Entry(n, sorted(set(names)), toks))
                for key in ("identifier", "hpo_id"):
                    if n.props.get(key):
                        self.by_id.setdefault(str(n.props[key]), n)
            self.entries[label] = ents

    @staticmethod
    def _score(q: str, qt: set[str], e: _Entry) -> float:
        best = 0.0
        for nm in e.names:
            r = difflib.SequenceMatcher(None, q, nm).ratio()
            if r > best:
                best = r
        if qt and e.tokens:
            j = len(qt & e.tokens) / len(qt | e.tokens)
            best = max(best, j)
        return round(best, 4)

    @staticmethod
    def _tokens(value: str) -> list[str]:
        return [t for t in value.replace("/", " ").replace("(", " ").replace(")", " ").split() if len(t) > 1]

    @staticmethod
    def _embedded_name(q_tokens: list[str], name_tokens: list[str]) -> bool:
        """True only for a complete, contiguous KG name inside a longer clinical phrase."""
        if len(name_tokens) < 2 or len(name_tokens) > len(q_tokens):
            return False
        width = len(name_tokens)
        return any(q_tokens[i:i + width] == name_tokens for i in range(len(q_tokens) - width + 1))

    @staticmethod
    def _head_compatible(q_tokens: list[str], e: _Entry) -> bool:
        """Prevent high character similarity from changing the clinical head noun (defect -> edema)."""
        if not q_tokens:
            return False
        q_head = q_tokens[-1].removesuffix("s")
        return any(TermIndex._tokens(nm) and TermIndex._tokens(nm)[-1].removesuffix("s") == q_head for nm in e.names)

    def resolve(self, text: str, node_type: str = "any", top_k: int = 5, threshold: float = 0.85) -> list[Candidate]:
        labels = LABEL_GROUPS.get(node_type, [node_type])
        ident = normalize_identifier(text)
        if ident in self.by_id:
            n = self.by_id[ident]
            if any(l in n.labels for l in labels):
                return [Candidate(n.ref, n.name, n.labels, 1.0, "exact_identifier", True)]
        q = normalize_name(text)
        q_tokens = self._tokens(q)
        qt = set(q_tokens)
        exact: list[Candidate] = []
        embedded: list[Candidate] = []
        scored: list[tuple[float, _Entry]] = []
        for label in labels:
            for e in self.entries.get(label, []):
                if q in e.names:
                    kind = "exact_name" if q == normalize_name(e.node.name) else "variant"
                    exact.append(Candidate(e.node.ref, e.node.name, e.node.labels, 1.0, kind, True))
                elif any(self._embedded_name(q_tokens, self._tokens(nm)) for nm in e.names):
                    embedded.append(Candidate(e.node.ref, e.node.name, e.node.labels, 0.99, "embedded_name", True))
                else:
                    s = self._score(q, qt, e)
                    if s >= 0.5:
                        scored.append((s, e))
        # de-duplicate exact hits (same node via several labels)
        seen, uniq = set(), []
        for c in exact:
            if c.ref not in seen:
                seen.add(c.ref); uniq.append(c)
        exact = uniq
        if len(exact) == 1:
            return exact
        if len(exact) > 1:
            for c in exact:
                c.matched, c.ambiguous = False, True
            return exact[:top_k]
        # A complete multi-token KG name inside a longer disclosed phrase is safer than fuzzy similarity.
        seen, uniq = set(), []
        for c in embedded:
            if c.ref not in seen:
                seen.add(c.ref); uniq.append(c)
        if len(uniq) == 1:
            return uniq
        if len(uniq) > 1:
            for c in uniq:
                c.matched, c.ambiguous = False, True
            return uniq[:top_k]
        scored.sort(key=lambda t: (-t[0], t[1].node.name))
        out: list[Candidate] = []
        for s, e in scored[:top_k]:
            if e.node.ref in seen:
                continue
            seen.add(e.node.ref)
            out.append(Candidate(e.node.ref, e.node.name, e.node.labels, s, "lexical", False))
        entries_by_ref = {e.node.ref: e for label in labels for e in self.entries.get(label, [])}
        above = [c for c in out if c.score >= threshold and self._head_compatible(q_tokens, entries_by_ref[c.ref])]
        if len(above) == 1 and (len(out) == 1 or out[1].score < threshold):
            above[0].matched = True
        elif len(above) > 1:
            for c in above:
                c.ambiguous = True
        return out


class DiseaseGrounder:
    def __init__(self, index: TermIndex, aliases: AliasTable, reader: KGReader) -> None:
        self.index, self.aliases, self.reader = index, aliases, reader

    def ground(self, text_or_id: str, threshold: float = 0.9) -> dict:
        amb = self.aliases.ambiguous(text_or_id)
        if amb:
            nodes = self.reader.get_nodes(amb)
            return {"status": "ambiguous", "node": None, "candidates": [
                Candidate(r, nodes[r].name if r in nodes else r, ["Disease"], 0.9, "ambiguous_abbreviation", False, True).to_dict()
                for r in amb], "reason": "ambiguous abbreviation; disambiguation required"}
        a = self.aliases.canonicalize(text_or_id)
        if a:
            nodes = self.reader.get_nodes([a.identifier])
            node = nodes.get(a.identifier)
            return {"status": "matched", "node": _node_dict(node) if node else {"ref": a.identifier, "name": a.canonical_name},
                    "matched_via": a.matched_via, "candidates": []}
        cands = self.index.resolve(text_or_id, "disease", threshold=threshold)
        hit = [c for c in cands if c.matched]
        if len(hit) == 1:
            node = self.reader.get_nodes([hit[0].ref]).get(hit[0].ref)
            return {"status": "matched", "node": _node_dict(node) if node else {"ref": hit[0].ref, "name": hit[0].name},
                    "matched_via": hit[0].match_kind, "candidates": [c.to_dict() for c in cands]}
        status = "ambiguous" if any(c.ambiguous for c in cands) else "unmatched"
        return {"status": status, "node": None, "candidates": [c.to_dict() for c in cands]}


class PhenotypeGrounder:
    def __init__(self, index: TermIndex, reader: KGReader) -> None:
        self.index, self.reader = index, reader

    def ground(self, text_or_hp: str, threshold: float = 0.88) -> dict:
        cands = self.index.resolve(text_or_hp, "phenotype", threshold=threshold)
        hit = [c for c in cands if c.matched]
        if len(hit) == 1:
            node = self.reader.get_nodes([hit[0].ref]).get(hit[0].ref)
            return {"status": "matched", "node": _node_dict(node) if node else {"ref": hit[0].ref, "name": hit[0].name},
                    "matched_via": hit[0].match_kind, "candidates": [c.to_dict() for c in cands]}
        status = "ambiguous" if any(c.ambiguous for c in cands) else "unmatched"
        return {"status": status, "node": None, "candidates": [c.to_dict() for c in cands]}


def _node_dict(n: Optional[NodeRec]) -> Optional[dict]:
    if n is None:
        return None
    return {"ref": n.ref, "name": n.name, "labels": n.labels, "identifier": n.identifier,
            "hpo_id": n.props.get("hpo_id"), "mondo_id": n.props.get("mondo_id"),
            "etiology_class": n.props.get("etiology_class"), "clinical_type": n.props.get("clinical_type")}
