"""KG identity: a cheap count fingerprint for every provenance record, and a full,
deterministic, checksummed snapshot export for benchmark freeze.

The count fingerprint is NOT a content snapshot (your §4). It detects most
accidental drift; the snapshot is the restorable, cryptographically verifiable record."""
from __future__ import annotations

import hashlib
import json
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Iterable, Optional

from .adapter import KGAdapter


def _canon(obj) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)


@dataclass
class KGFingerprint:
    kg_version_label: str
    node_count: int
    rel_count: int
    label_counts: dict[str, int]
    rel_type_counts: dict[str, int]
    counts_sha256: str
    computed_at: float = field(default_factory=time.time)

    @property
    def short(self) -> str:
        return f"{self.kg_version_label}@{self.counts_sha256[:12]}"

    def to_dict(self) -> dict:
        return asdict(self)


def fingerprint_from_counts(label: str, node_count: int, rel_count: int,
                            label_counts: dict[str, int], rel_type_counts: dict[str, int]) -> KGFingerprint:
    digest = hashlib.sha256(_canon({
        "nodes": node_count, "rels": rel_count,
        "labels": dict(sorted(label_counts.items())), "rels_by_type": dict(sorted(rel_type_counts.items())),
    }).encode()).hexdigest()
    return KGFingerprint(label, node_count, rel_count, dict(sorted(label_counts.items())),
                         dict(sorted(rel_type_counts.items())), digest)


def compute_fingerprint(adapter: KGAdapter) -> KGFingerprint:
    counts = adapter.run_named("graph_counts")[0]
    lc = {r["label"]: r["c"] for r in adapter.run_named("label_counts")}
    rc = {r["t"]: r["c"] for r in adapter.run_named("rel_type_counts")}
    return fingerprint_from_counts(adapter.settings.kg_version_label, counts["nodes"], counts["rels"], lc, rc)


# ---------------------------------------------------------------- snapshot export

def _node_sort_key(n: dict) -> tuple:
    p = n.get("props") or {}
    return ("|".join(sorted(n.get("labels") or [])), str(p.get("identifier") or ""), str(p.get("name") or ""),
            str(n.get("element_id")))


def _rel_sort_key(r: dict) -> tuple:
    return (r.get("type", ""), str(r.get("start_id")), str(r.get("end_id")), _canon(r.get("props") or {}))


def content_checksum(nodes: Iterable[dict], rels: Iterable[dict]) -> str:
    """Order-independent sha256 over canonical JSON of sorted nodes then sorted rels."""
    h = hashlib.sha256()
    for n in sorted(nodes, key=_node_sort_key):
        h.update(_canon({"labels": sorted(n.get("labels") or []), "props": n.get("props") or {},
                         "element_id": n.get("element_id")}).encode())
        h.update(b"\n")
    h.update(b"--rels--\n")
    for r in sorted(rels, key=_rel_sort_key):
        h.update(_canon({"type": r.get("type"), "start_id": r.get("start_id"), "end_id": r.get("end_id"),
                         "props": r.get("props") or {}, "element_id": r.get("element_id")}).encode())
        h.update(b"\n")
    return h.hexdigest()


@dataclass
class SnapshotManifest:
    kg_version_label: str
    created_at: float
    node_count: int
    rel_count: int
    content_sha256: str
    nodes_file: str
    rels_file: str
    fingerprint: dict

    def to_dict(self) -> dict:
        return asdict(self)


def export_snapshot(adapter: KGAdapter, out_dir: Path, fingerprint: Optional[KGFingerprint] = None) -> SnapshotManifest:
    """Write nodes.jsonl, rels.jsonl (sorted) and manifest.json with a content checksum."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    nodes = sorted(adapter.stream_named("snapshot_nodes"), key=_node_sort_key)
    rels = sorted(adapter.stream_named("snapshot_rels"), key=_rel_sort_key)
    nodes_file, rels_file = out_dir / "nodes.jsonl", out_dir / "rels.jsonl"
    with nodes_file.open("w", encoding="utf-8") as f:
        for n in nodes:
            f.write(_canon(n) + "\n")
    with rels_file.open("w", encoding="utf-8") as f:
        for r in rels:
            f.write(_canon(r) + "\n")
    fp = fingerprint or compute_fingerprint(adapter)
    manifest = SnapshotManifest(adapter.settings.kg_version_label, time.time(), len(nodes), len(rels),
                                content_checksum(nodes, rels), nodes_file.name, rels_file.name, fp.to_dict())
    (out_dir / "manifest.json").write_text(json.dumps(manifest.to_dict(), indent=2, sort_keys=True))
    return manifest
