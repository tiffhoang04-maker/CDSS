from __future__ import annotations

import os
import subprocess
import time
from dataclasses import asdict, dataclass, field
from typing import Optional
from uuid import uuid4


_REPO_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))


def code_version() -> str:
    """Commit of the server's own repository, resolved from this file's location rather than the launch folder, so a server
    started from an external runner folder still records the real commit."""
    env = os.environ.get("CDSS_CODE_VERSION")
    if env:
        return env
    try:
        sha = subprocess.check_output(["git", "rev-parse", "--short", "HEAD"], cwd=_REPO_DIR, stderr=subprocess.DEVNULL,
                                      timeout=5).decode().strip()
        dirty = subprocess.call(["git", "diff", "--quiet"], cwd=_REPO_DIR, stderr=subprocess.DEVNULL, timeout=5) != 0
        return sha + ("-dirty" if dirty else "")
    except Exception:  # noqa: BLE001
        return "unknown"


@dataclass
class RunContext:
    run_id: str = field(default_factory=lambda: "run_" + uuid4().hex)
    started_at: float = field(default_factory=time.time)
    code_version: str = field(default_factory=code_version)
    kg_fingerprint: Optional[str] = None
    kg_version_label: Optional[str] = None
    encounter_id: Optional[str] = None
    mode: Optional[str] = None

    def to_dict(self) -> dict:
        return asdict(self)
