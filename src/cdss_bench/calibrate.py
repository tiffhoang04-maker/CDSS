"""Calibrate candidate matchers against a labelled routing set.

  python -m cdss_bench.calibrate benchmark/matcher_calibration/case_002_vibrio_shrimp.yaml \
      --config keyword --config claude-sonnet-5-5@low --config claude-sonnet-5-5@high --config claude-opus-5-5@low \
      --repeat claude-sonnet-5-5@low --out benchmark/matcher_calibration/results

Scoring per item (routing only, before disclosure rules): chosen = matched rows plus a pseudo-row for the treatment or
opening-presentation paths. miss = an expected row not chosen; leak = a chosen row outside expected + acceptable,
split into documented leaks (real case facts) and undocumented leaks (a harmless "Not documented").
"""
from __future__ import annotations

import argparse
import json
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Optional

import yaml

from .answer_bank import AnswerBank
from .disclosure import OPENING_PSEUDO_ROW, TREATMENT_PSEUDO_ROW, DisclosureSession, RequestItem

REPO = Path(__file__).resolve().parents[2]


def chosen_rows(session: DisclosureSession, item: dict) -> tuple[set[str], dict]:
    path, rows, check = session.match(RequestItem(ref="question:0", kind="question", text=item["text"]),
                                      follow_up=bool(item.get("after_plan")))
    chosen = {r.id for r in rows}
    if path == "treatment_question":
        chosen.add(TREATMENT_PSEUDO_ROW)
    elif path == "opening_presentation":
        chosen.add(OPENING_PSEUDO_ROW)
    return chosen, {"path": path, **check}


def score_item(item: dict, chosen: set[str], bank: AnswerBank) -> dict:
    expected, acceptable = set(item.get("expected") or []), set(item.get("acceptable") or [])
    # a chosen parent (E2) covers its documented components
    covered = chosen | {r.id for r in bank.rows if r.parent_id in chosen and r.documented}
    missed = sorted(expected - covered)
    leaks = sorted(chosen - expected - acceptable)
    doc_leaks = [i for i in leaks if not i.startswith("_") and bank.row(i).documented]
    return {"missed": missed, "leaks": leaks, "documented_leaks": doc_leaks, "covered": not missed,
            "exact": not missed and not leaks}


def make_session(bank: AnswerBank, config: str):
    if config == "keyword":
        return DisclosureSession(bank), None
    from .llm_matcher import ClaudeCliMatcher
    model, _, effort = config.partition("@")
    m = ClaudeCliMatcher(model=model, effort=effort or None)
    return DisclosureSession(bank, semantic_matcher=m, match_mode="semantic_first"), m


def run_config(bank: AnswerBank, items: list[dict], config: str, workers: int) -> dict:
    session, matcher = make_session(bank, config)
    t0 = time.time()
    with ThreadPoolExecutor(max_workers=1 if matcher is None else workers) as pool:
        picked = list(pool.map(lambda it: chosen_rows(session, it), items))
    per_item = []
    for it, (chosen, check) in zip(items, picked):
        per_item.append({"id": it["id"], "source": it["source"], "text": it["text"], "chosen": sorted(chosen),
                         "expected": it.get("expected") or [], "acceptable": it.get("acceptable") or [],
                         **score_item(it, chosen, bank), "check": check})
    calls = matcher.calls if matcher else []
    return {"config": config, "wall_s": round(time.time() - t0, 1), "items": per_item, "summary": summarize(per_item),
            "calls": calls, "cost_usd": round(sum(c.get("cost_usd") or 0 for c in calls), 4),
            "errors": sum(1 for c in calls if c.get("is_error")),
            "mean_thinking_tokens": round(sum(c.get("thinking_tokens") or 0 for c in calls) / len(calls), 1) if calls else 0,
            "resolved_models": sorted({m for c in calls for m in c.get("resolved_models", [])})}


def summarize(per_item: list[dict], exclude_sources: tuple[str, ...] = ()) -> dict:
    rows = [r for r in per_item if r["source"] not in exclude_sources]
    n = len(rows) or 1
    by_source = {}
    for s in sorted({r["source"] for r in rows}):
        sub = [r for r in rows if r["source"] == s]
        by_source[s] = {"n": len(sub), "coverage": round(sum(r["covered"] for r in sub) / len(sub), 3),
                        "documented_leaks": sum(bool(r["documented_leaks"]) for r in sub)}
    return {"n": len(rows), "coverage": round(sum(r["covered"] for r in rows) / n, 3),
            "exact": round(sum(r["exact"] for r in rows) / n, 3),
            "documented_leak_rate": round(sum(bool(r["documented_leaks"]) for r in rows) / n, 3),
            "any_leak_rate": round(sum(bool(r["leaks"]) for r in rows) / n, 3), "by_source": by_source}


def agreement(a: dict, b: dict) -> float:
    pa = {r["id"]: r["chosen"] for r in a["items"]}
    pb = {r["id"]: r["chosen"] for r in b["items"]}
    return round(sum(pa[k] == pb[k] for k in pa) / len(pa), 3)


def main(argv: Optional[list[str]] = None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("labels")
    ap.add_argument("--config", action="append", required=True, help="'keyword' or model@effort")
    ap.add_argument("--repeat", action="append", default=[], help="configs to run a second time for consistency")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--out", default=str(REPO / "benchmark/matcher_calibration/results"))
    args = ap.parse_args(argv)

    spec = yaml.safe_load(Path(args.labels).read_text())
    bank = AnswerBank.from_yaml(REPO / spec["answer_bank"])
    items = spec["items"]
    for it in items:                      # every label must name a real row
        for rid in (it.get("expected") or []) + (it.get("acceptable") or []):
            if not rid.startswith("_"):
                bank.row(rid)
    out_dir = Path(args.out) / time.strftime("%Y%m%d-%H%M%S")
    out_dir.mkdir(parents=True, exist_ok=True)

    results = {}
    for config in args.config:
        results[config] = run_config(bank, items, config, args.workers)
        (out_dir / f"{config.replace('@', '_')}.json").write_text(json.dumps(results[config], indent=2))
        print(config, json.dumps(results[config]["summary"]), "cost", results[config]["cost_usd"], flush=True)
    repeats = {}
    for config in args.repeat:
        second = run_config(bank, items, config, args.workers)
        (out_dir / f"{config.replace('@', '_')}_repeat.json").write_text(json.dumps(second, indent=2))
        repeats[config] = {"agreement": agreement(results[config], second), "repeat_summary": second["summary"],
                           "cost_usd": second["cost_usd"]}
        print("repeat", config, repeats[config]["agreement"], flush=True)

    acc = spec.get("acceptance") or {}
    table = []
    for config, res in results.items():
        s = res["summary"]
        rep = repeats.get(config, {}).get("agreement")
        passes = (s["documented_leak_rate"] <= acc.get("documented_leak_rate", 0) and s["coverage"] >= acc.get("min_coverage", 0.95)
                  and (rep is None or rep >= acc.get("min_repeat_agreement", 0.95)))
        table.append({"config": config, **{k: s[k] for k in ("n", "coverage", "exact", "documented_leak_rate", "any_leak_rate")},
                      "coverage_excluding_probe_tuned": summarize(res["items"], ("probe_tuned",))["coverage"],
                      "repeat_agreement": rep, "cost_usd": res["cost_usd"], "errors": res["errors"],
                      "mean_thinking_tokens": res["mean_thinking_tokens"], "wall_s": res["wall_s"],
                      "resolved_models": res["resolved_models"], "meets_acceptance": passes})
    report = {"labels": args.labels, "labels_status": spec.get("status"), "answer_bank_sha256": bank.sha256,
              "acceptance": acc, "table": table, "repeats": repeats}
    (out_dir / "report.json").write_text(json.dumps(report, indent=2))
    print(json.dumps(table, indent=2))
    print("written to", out_dir)


if __name__ == "__main__":
    main()
