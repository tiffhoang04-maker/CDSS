#!/usr/bin/env python3
"""Read-only connectivity + schema self-test + fingerprint. Prints JSON. Never writes."""
from __future__ import annotations

import json
import sys
from dataclasses import asdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from cdss.kg.adapter import KGAdapter  # noqa: E402
from cdss.kg.fingerprint import compute_fingerprint  # noqa: E402
from cdss.settings import load_settings  # noqa: E402


def main() -> int:
    s = load_settings()
    use_ro = "--readonly-account" in sys.argv
    a = KGAdapter(s, use_readonly_account=use_ro)
    try:
        a.verify_connectivity()
        rep = a.self_test()
        fp = compute_fingerprint(a)
        print(json.dumps({"self_test": asdict(rep), "fingerprint": fp.to_dict(),
                          "using_readonly_account": a.using_readonly_account,
                          "env_file": s.env_file_used}, indent=2, default=str))
        return 0 if rep.ok else 2
    finally:
        a.close()


if __name__ == "__main__":
    raise SystemExit(main())
