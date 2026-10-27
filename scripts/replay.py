#!/usr/bin/env python3
"""Rebuild every DerivedState from events and assert equality with the cached copy.
Exit 0 when all match; 1 otherwise. Usage: python scripts/replay.py [store_path]"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from cdss.settings import load_settings  # noqa: E402
from cdss.store.sqlite_store import SQLiteStore  # noqa: E402


def main() -> int:
    path = sys.argv[1] if len(sys.argv) > 1 else load_settings().store_path
    store = SQLiteStore(path)
    mismatches = 0
    pairs = store.all_encounter_ids()
    for patient_id, encounter_id in pairs:
        cached = store.get_state(patient_id, encounter_id)
        rebuilt = store.rebuild_state(patient_id, encounter_id)
        if cached.model_dump(mode="json") != rebuilt.model_dump(mode="json") or cached.state_hash != rebuilt.state_hash:
            mismatches += 1
            print(f"MISMATCH {encounter_id}: cached={cached.state_hash} rebuilt={rebuilt.state_hash}")
    print(f"encounters={len(pairs)} mismatches={mismatches}")
    return 1 if mismatches else 0


if __name__ == "__main__":
    raise SystemExit(main())
