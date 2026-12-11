"""Run one case once with one model in one arm.

  PYTHONPATH=src .venv/bin/python -m cdss_bench.run --case case_002_vibrio_shrimp --arm llm_only --model claude-haiku-5-5
  PYTHONPATH=src .venv/bin/python -m cdss_bench.run --case case_002_vibrio_shrimp --arm kg --model claude-haiku-5-5

Each run gets its own folder under benchmark/runs/<case>/ (see RunRecorder for the files). The run ends as:
  completed      the model finished the case; the run can be scored
  invalid        the matcher, the treatment classifier or the model under test failed (the reason is in manifest.json)
  stopped_limit  the turn or cost limit was reached
  stalled        several turns in a row made no valid progress
"""
from __future__ import annotations

import argparse
import hashlib
import json
import time
from pathlib import Path
from typing import Optional

import yaml

from .answer_bank import AnswerBank
from .arm_kg import TOOL_PREFIX, host_instructions, make_exporter, run_kg, write_mcp_config
from .arm_llm_only import load_instructions, run_llm_only
from .disclosure import DisclosureSession, RoutingCache
from .llm_matcher import ClaudeCliMatcher
from .runlib import INVALID, REPO, Limits, RunRecorder, code_version, limits_dict
from .session import ClaudeSession, TestedModelError
from .treatment import TreatmentClassifier, make_cli_classifier

ARMS = ("llm_only", "kg")


def intake_aliases() -> dict:
    path = REPO / "config/intake_schema.yaml"
    return dict((yaml.safe_load(path.read_text()) or {}).get("aliases") or {}) if path.exists() else {}


def main(argv: Optional[list[str]] = None) -> dict:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--case", required=True, help="folder name under benchmark/references/")
    ap.add_argument("--arm", required=True, choices=ARMS)
    ap.add_argument("--model", required=True, help="model under test, as a full model id")
    ap.add_argument("--effort", default=None, help="effort level for the model under test (default: the CLI's default)")
    ap.add_argument("--matcher", default="claude-sonnet-5-5@low", help="matcher and treatment classifier, as model@effort")
    ap.add_argument("--label", default=None, help="free label added to the run folder name, e.g. trial")
    ap.add_argument("--max-turns", type=int, default=Limits.max_model_turns)
    ap.add_argument("--max-cost", type=float, default=Limits.max_cost_usd)
    ap.add_argument("--runs-dir", default=str(REPO / "benchmark/runs"))
    args = ap.parse_args(argv)

    bank = AnswerBank.from_yaml(REPO / "benchmark/references" / args.case / "answer_bank.yaml")
    limits = Limits(max_model_turns=args.max_turns, max_cost_usd=args.max_cost)
    m_model, _, m_effort = args.matcher.partition("@")
    matcher = ClaudeCliMatcher(m_model, m_effort or None)
    name = "__".join(x for x in (time.strftime("%Y%m%d-%H%M%S"), args.model, args.arm, args.label) if x)
    run_dir = Path(args.runs_dir) / args.case / name
    manifest = {
        "case_id": bank.case_id, "case_role": bank.role, "answer_bank_sha256": bank.sha256, "answer_bank_status": bank.status,
        "arm": args.arm, "tested_model": {"model": args.model, "effort": args.effort},
        "matcher": matcher.describe(), "match_mode": "semantic_first", "routing_cache_scope": "per_run",
        "limits": limits_dict(limits), "code_version": code_version(), "label": args.label,
    }
    rec = RunRecorder(run_dir, manifest)
    cache = RoutingCache(run_dir / "routing_cache.json", {"answer_bank_sha256": bank.sha256, "matcher": manifest["matcher"]})
    disclosure = DisclosureSession(bank, intake_aliases=intake_aliases(), semantic_matcher=matcher, match_mode="semantic_first",
                                   routing_cache=cache)
    classifier_call = None
    try:
        if args.arm == "llm_only":
            system_prompt = load_instructions()
            classifier_call = make_cli_classifier(m_model, m_effort or None)
            rec.manifest.update({"system_prompt_sha256": hashlib.sha256(system_prompt.encode()).hexdigest(),
                                 "treatment_classifier": classifier_call.describe()})
            session = ClaudeSession(args.model, system_prompt, effort=args.effort, timeout_s=limits.turn_timeout_s)
            result = run_llm_only(bank, session, disclosure, TreatmentClassifier(classifier_call), rec, limits)
        else:
            mcp_config, store, server = write_mcp_config(run_dir)
            system_prompt = host_instructions(server)
            rec.manifest.update({"system_prompt_sha256": hashlib.sha256(system_prompt.encode()).hexdigest()})
            session = ClaudeSession(args.model, system_prompt, effort=args.effort, mcp_config=str(mcp_config),
                                    allowed_tool_prefix=TOOL_PREFIX, timeout_s=limits.turn_timeout_s)
            result = run_kg(bank, session, disclosure, rec, limits, make_exporter(server, store))
    except TestedModelError as exc:          # raised before the arm loop could record it, e.g. a launch that is not confined
        result = rec.finish(INVALID, exc.reason, f"Run stopped and marked invalid before it started: {exc}")
    calls = matcher.calls + (classifier_call.calls if classifier_call else [])
    (run_dir / "matcher_calls.jsonl").write_text("\n".join(json.dumps(c, default=str) for c in calls) + ("\n" if calls else ""))
    result = rec.finish(result["status"], result["end_reason"], result["end_message"],
                        {"matcher_calls": len(calls), "matcher_cost_usd": round(sum(c.get("cost_usd") or 0 for c in calls), 4)})
    print(f"\n{result['status'].upper()}: {result['end_message']}")
    print(f"model turns: {result.get('model_turns')}, request turns: {result.get('request_turns')}, plans: {result.get('plans_committed')}, "
          f"tested-model cost ${result.get('tested_model_cost_usd')}, matcher cost ${result.get('matcher_cost_usd')}")
    print(f"run folder: {run_dir}")
    return result


if __name__ == "__main__":
    main()
