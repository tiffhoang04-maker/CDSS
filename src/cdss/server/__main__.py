"""Run the MCP server over stdio: python -m cdss.server [--tiers clinical_llm,admin,harness]"""
from __future__ import annotations

import argparse
import logging
import sys

from .app import build_app
from .context import build_context


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tiers", default="clinical_llm", help="comma-separated exposure tiers to register")
    ap.add_argument("--config-dir", default=None)
    ap.add_argument("--log-level", default="WARNING")
    args = ap.parse_args()
    logging.basicConfig(level=args.log_level, stream=sys.stderr)
    ctx = build_context(config_dir=args.config_dir)
    for w in ctx.startup_warnings:
        logging.getLogger("cdss").warning(w)
    app = build_app(ctx, tuple(t.strip() for t in args.tiers.split(",") if t.strip()))
    app.run(transport="stdio")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
