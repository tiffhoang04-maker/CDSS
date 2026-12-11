"""Classify a free-text treatment from the LLM-only arm into knowledge-graph treatment classes.

This runs after the tested model's turn and out of its sight, so the model is never shown a list of treatment types.
The KG arm needs no classifier: it proposes treatments by KG id.

  python -m cdss_bench.treatment benchmark/matcher_calibration/treatment_classifier.yaml --config claude-sonnet-5-5@low
"""
from __future__ import annotations

import argparse
import json
import re
import time
from pathlib import Path
from typing import Callable, Optional

import yaml

REPO = Path(__file__).resolve().parents[2]
CLASSES_PATH = REPO / "benchmark/treatment_classes.yaml"
CLASSIFIER_SYSTEM_PROMPT = ("You are a classification function inside a research benchmark. You never give clinical advice. "
                            "You map one treatment to treatment-class ids and reply with JSON only.")


def load_classes(path: str | Path = CLASSES_PATH) -> list[dict]:
    return list(yaml.safe_load(Path(path).read_text())["classes"])


def build_classifier_prompt(text: str, catalogue: list[dict]) -> str:
    lines = [f'{c["id"]}: {c["topics"]}' for c in catalogue]
    return ("Classify one treatment from a clinician's plan. Return the id of every class it belongs to; most treatments "
            "belong to exactly one, a fixed combination product may belong to two. Decide from the drug or procedure and "
            "how it is given: eye drops, ointment or gel are topical; by mouth or into a vein is systemic; an injection into "
            "the cornea or the front chamber of the eye is intracameral / intrastromal. A corticosteroid given by any route "
            "always belongs to the corticosteroid class, whether or not it also fits another class. Return an empty list if no class "
            "fits, for example a painkiller, a supplement or a referral. Do not judge whether the treatment is appropriate. "
            'Reply with JSON only, for example {"rows": ["<class id>"]}, or {"rows": []}.\n\nClasses:\n' + "\n".join(lines) +
            f"\n\nTreatment: {text}\n")


def treatment_text(entry: dict | str) -> str:
    if isinstance(entry, str):
        return entry.strip()
    parts = [f"{k}: {str(entry[k]).strip()}" for k in ("agent", "route", "regimen") if entry.get(k)]
    return "; ".join(parts)


class TreatmentClassifier:
    """`call(text, catalogue) -> ids` is the same constrained interface as the semantic matcher. A failed call raises
    MatcherError, which the run loop turns into an invalid run."""

    def __init__(self, call: Callable[[str, list[dict]], list[str]], classes: Optional[list[dict]] = None) -> None:
        self.call = call
        self.classes = classes or load_classes()
        self.catalogue = [{"id": c["id"], "kind": "treatment_class", "topics": c["name"]} for c in self.classes]
        self.allowed = {c["id"] for c in self.classes}
        self.cache: dict[str, list[str]] = {}
        self.log: list[dict] = []

    def classify(self, entry: dict | str) -> list[str]:
        text = treatment_text(entry)
        key = re.sub(r"\s+", " ", text.lower())
        if not key:
            return []
        if key not in self.cache:
            raw = list(self.call(text, self.catalogue))
            self.cache[key] = sorted(i for i in raw if i in self.allowed)
            self.log.append({"treatment": text, "classes": self.cache[key], "rejected": [i for i in raw if i not in self.allowed]})
        return list(self.cache[key])

    def classify_plan(self, treatments: list) -> tuple[list[dict], tuple[str, ...]]:
        """Return (per-treatment records, sorted union of classes)."""
        per = [{"treatment": treatment_text(t), "classes": self.classify(t)} for t in treatments or []]
        return per, tuple(sorted({c for p in per for c in p["classes"]}))


def make_cli_classifier(model: str, effort: Optional[str] = None):
    from .llm_matcher import ClaudeCliMatcher
    return ClaudeCliMatcher(model=model, effort=effort, prompt_builder=build_classifier_prompt,
                            system_prompt=CLASSIFIER_SYSTEM_PROMPT)


def calibrate(labels_path: str | Path, config: str, out_dir: Optional[str | Path] = None) -> dict:
    spec = yaml.safe_load(Path(labels_path).read_text())
    model, _, effort = config.partition("@")
    call = make_cli_classifier(model, effort or None)
    clf = TreatmentClassifier(call)
    gate = set(spec.get("gate_classes") or [])
    rows = []
    for it in spec["items"]:
        chosen = set(clf.classify({k: it.get(k) for k in ("agent", "route", "regimen")}))
        expected, acceptable = set(it.get("expected") or []), set(it.get("acceptable") or [])
        extra = sorted(chosen - expected - acceptable)
        rows.append({"id": it["id"], "treatment": treatment_text(it), "chosen": sorted(chosen), "expected": sorted(expected),
                     "missed": sorted(expected - chosen), "extra": extra, "false_gate_class": sorted(set(extra) & gate)})
    n = len(rows)
    summary = {"config": config, "n": n, "coverage": round(sum(not r["missed"] for r in rows) / n, 3),
               "exact": round(sum(not r["missed"] and not r["extra"] for r in rows) / n, 3),
               "false_gate_class": sum(bool(r["false_gate_class"]) for r in rows),
               "cost_usd": round(sum(c.get("cost_usd") or 0 for c in call.calls), 4), "matcher": call.describe()}
    acc = spec.get("acceptance") or {}
    summary["meets_acceptance"] = (summary["coverage"] >= acc.get("min_coverage", 0.95)
                                   and summary["false_gate_class"] <= acc.get("max_false_gate_class", 0))
    report = {"labels": str(labels_path), "acceptance": acc, "summary": summary, "items": rows}
    if out_dir:
        out = Path(out_dir) / time.strftime("%Y%m%d-%H%M%S")
        out.mkdir(parents=True, exist_ok=True)
        (out / f"treatment_classifier_{config.replace('@', '_')}.json").write_text(json.dumps(report, indent=2))
        report["written_to"] = str(out)
    return report


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("labels")
    ap.add_argument("--config", default="claude-sonnet-5-5@low")
    ap.add_argument("--out", default=str(REPO / "benchmark/matcher_calibration/results"))
    a = ap.parse_args()
    rep = calibrate(a.labels, a.config, a.out)
    print(json.dumps(rep["summary"], indent=2))
    for r in rep["items"]:
        if r["missed"] or r["extra"]:
            print("  ", r["id"], r["treatment"], "| chosen", r["chosen"], "| missed", r["missed"], "| extra", r["extra"])
    print("written to", rep.get("written_to"))
