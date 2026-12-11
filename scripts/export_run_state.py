"""Print the state of a benchmark run's CDSS store as JSON, for the run loop in src/cdss_bench (which never imports cdss).

  python scripts/export_run_state.py <store.sqlite3>            summary of the most recently opened encounter
  python scripts/export_run_state.py <store.sqlite3> --bundle   the same plus the full export bundle (events, derived state)

Run only between model turns, when the MCP server process for the run is not running.
"""
from __future__ import annotations

import json
import sys

from cdss.store.sqlite_store import SQLiteStore


def summary(store: SQLiteStore, bundle: bool) -> dict:
    ids = store.all_encounter_ids()
    if not ids:
        return {"encounter": None, "encounter_count": 0}
    encounters = sorted((store.get_encounter(p, e) for p, e in ids), key=lambda enc: enc.opened_at)
    enc = encounters[-1]
    state = store.get_state(enc.patient_id, enc.encounter_id)
    fields = store.get_patient(enc.patient_id).fields or {}
    # Same rule as ClinicalOps._open_request_items: an item is open until answered; an intake field closes once its
    # status is anything other than not_yet_asked.
    open_items = []
    for req in state.requests:
        for item in req["items"]:
            if item["ref"] in req["answered"]:
                continue
            if item["kind"] == "intake_field" and (fields.get(item["text"]) or {}).get("status", "not_yet_asked") != "not_yet_asked":
                continue
            open_items.append({"request_event_id": req["event_id"], "timepoint": req.get("timepoint"), "ref": item["ref"],
                               "kind": item["kind"], "stage": item.get("stage"), "text": item.get("text")})
    plan = next((p for p in state.plan_commits if p["event_id"] == state.active_plan_event_id), None)
    rec_ids = set(plan["recommendation_event_ids"]) if plan else set()
    classes = sorted({ref for r in state.recommendations if r["event_id"] in rec_ids
                      for ref in (r.get("content") or {}).get("requested_action_refs", [])})
    out = {
        "encounter": {"patient_id": enc.patient_id, "encounter_id": enc.encounter_id, "mode": enc.mode.value},
        "encounter_count": len(ids),
        "last_seq": state.last_seq,
        "open_items": open_items,
        "request_count": len(state.requests),
        "has_plan": plan is not None,
        "plan_count": len(state.plan_commits),
        "active_plan": {"event_id": plan["event_id"], "recommendation_status": plan["recommendation_status"],
                        "decision_point": plan["decision_point"], "treatment_classes": classes} if plan else None,
        "finalized": state.finalized,
        "closed": state.closed,
    }
    if bundle:
        out["bundle"] = store.export_bundle(enc.patient_id, enc.encounter_id)
    return out


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    s = SQLiteStore(sys.argv[1])
    try:
        print(json.dumps(summary(s, "--bundle" in sys.argv[2:]), default=str))
    finally:
        s.close()
