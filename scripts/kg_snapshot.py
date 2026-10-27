#!/usr/bin/env python3
"""Export a deterministic, checksummed read-only snapshot of integrated2 for benchmark freeze.
Usage: python scripts/kg_snapshot.py <out_dir>"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from cdss.kg.adapter import KGAdapter  # noqa: E402
from cdss.kg.fingerprint import export_snapshot  # noqa: E402
from cdss.settings import load_settings  # noqa: E402


def main() -> int:
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    a = KGAdapter(load_settings())
    try:
        m = export_snapshot(a, Path(sys.argv[1]))
        print(json.dumps(m.to_dict(), indent=2, default=str))
        return 0
    finally:
        a.close()


if __name__ == "__main__":
    raise SystemExit(main())
