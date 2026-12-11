"""Write a readable audit sheet (audit.md) for a run, from its simulator log. No model is called.

  PYTHONPATH=src .venv/bin/python -m cdss_bench.audit benchmark/runs/<case>/<run folder>

The sheet has one row per item the model asked for: what it asked, which answer-bank rows were used, what was sent
back, what was withheld and why, and a note wherever the two matching methods disagreed.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from .answer_bank import AnswerBank
from .runlib import REPO

HOW_TO = """## How to audit

Keep the paper or the answer sheet open beside this file. For each numbered row, compare **Model asked** with **Sent to the model** and decide:

- **OK**: the answer is what the paper supports for that question, and nothing more.
- **A, wrong answer**: the answer does not match the paper.
- **B, false "not documented"**: the paper does document it, but the model was told it does not.
- **C, too much**: the answer gives a finding the model did not ask about.
- **D, wrongly withheld**: something in the Withheld column should have been given at that point.
- **E, unclear wording**: the answer is right but could be misread.

Rows with a note in the **Check** column are the ones most worth reading closely. Write the row number and letter for anything that is not OK.
"""


def _cell(text) -> str:
    return str(text if text is not None else "").replace("|", "\\|").replace("\n", " ").strip()


def _why(reason: str, row, asked_time) -> str:
    kind, _, detail = reason.partition(":")
    if kind == "requires_answered_rows":
        return f"needs {detail} to be disclosed first"
    if detail == "no_committed_plan":
        return "no plan committed yet"
    if detail == "treatment_class_not_eligible":
        return "the committed plan has no treatment class that unlocks follow-up"
    if detail == "timepoint_mismatch":
        return f"asked about \"{asked_time or 'no time stated'}\"; this row is for \"{row.timepoint}\""
    return reason


def build(run_dir: str | Path) -> str:
    run = Path(run_dir)
    manifest = json.loads((run / "manifest.json").read_text())
    bank = AnswerBank.from_yaml(REPO / "benchmark/references" / manifest["case_id"] / "answer_bank.yaml")
    entries = [json.loads(line) for line in (run / "simulator_log.jsonl").read_text().splitlines() if line.strip()]
    entries = [e for e in entries if not e.get("event")]
    out = [f"# Audit sheet\n", f"{manifest['case_id']} · {manifest['arm']} arm · {manifest['tested_model']['model']} · "
           f"ended: {manifest.get('status')} ({manifest.get('end_reason')})\n"]
    if bank.sha256 != manifest.get("answer_bank_sha256"):
        out.append("> The answer bank has changed since this run. Row wording below is the current bank's; what was sent is as recorded.\n")
    flagged = 0
    body: list[str] = []
    n = 0
    last_request = object()
    for e in entries:
        if e.get("request_id") != last_request:
            last_request = e.get("request_id")
            plan = e.get("plan") or {}
            phase = "follow-up" if e.get("phase") == "follow_up" else "initial visit"
            body.append(f"\n### Request `{last_request}`\n\nTime stated by the model: **{e.get('timepoint') or 'none'}** · answered from: "
                        f"**{phase}** · plan committed before this request: **{'yes' if plan.get('has_plan') else 'no'}**"
                        + (f" (treatment classes: {', '.join(plan.get('treatment_classes') or []) or 'none'})" if plan.get("has_plan") else "") + "\n")
            body.append("| # | Model asked | Rows used | Sent to the model | Withheld | Check |\n|---|---|---|---|---|---|")
        n += 1
        item, check = e["item"], e.get("crosscheck") or {}
        asked = item.get("text") or item.get("ref")
        if item.get("kind") == "action":
            asked = f"{asked} (KG action `{item.get('ref')}`)"
        elif item.get("kind") == "intake_field":
            asked = f"{asked} (intake field)"
        rows = ", ".join(f"{d['row']} ({'documented' if bank.row(d['row']).documented else 'not documented'})" for d in e["disclosed"]) or "none"
        withheld = "; ".join(f"{w['row']}: {_why(w['reason'], bank.row(w['row']), e.get('timepoint'))}" for w in e["withheld"])
        notes = []
        if e["path"] == "unmatched":
            notes.append("No row matched, so the default answer was sent.")
        if e["path"] == "action_by_name":
            notes.append("The bank does not list this action id; it was looked up by name.")
        missed_by_matcher = [r for r in check.get("keyword_rows") or [] if r not in (check.get("semantic_ids") or [])
                             and bank.row(r).documented and bank.row(r).parent_id not in (check.get("semantic_ids") or [])]
        if missed_by_matcher:
            notes.append(f"Keywords also pointed to documented row(s) {missed_by_matcher} that the matcher did not choose.")
        if check.get("agrees_with_exact") is False:
            notes.append(f"Exact id gave {e['matched_rows'] or 'nothing'}; the matcher, from the name, chose {check.get('semantic_rows') or 'nothing'}.")
        if check.get("semantic_rejected"):
            notes.append(f"Matcher named rows that were not on offer: {check['semantic_rejected']}.")
        if e["withheld"]:
            notes.append("Something was withheld.")
        flagged += bool(notes)
        body.append(f"| {n} | {_cell(asked)} | {_cell(rows)} | {_cell(e['reply'])} | {_cell(withheld)} | {_cell(' '.join(notes))} |")
    out.append(f"{n} items were asked across {len({e.get('request_id') for e in entries})} requests; {flagged} have a note in the Check column.\n")
    out.append(HOW_TO)
    out.append("## Items" + "\n".join(body) + "\n")
    protocol = run / "protocol_events.jsonl"
    if protocol.exists() and protocol.read_text().strip():
        out.append("## Turns where the simulator refused or nudged\n")
        for line in protocol.read_text().splitlines():
            ev = json.loads(line)
            out.append(f"- after message {ev['after_turn']}: {ev['kind'].replace('_', ' ')}: {ev['detail']}")
        out.append("")
    return "\n".join(out)


def write(run_dir: str | Path) -> Path:
    path = Path(run_dir) / "audit.md"
    path.write_text(build(run_dir))
    return path


if __name__ == "__main__":
    for arg in sys.argv[1:]:
        print("written", write(arg))
