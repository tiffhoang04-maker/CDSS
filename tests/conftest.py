import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

CONFIG_DIR = ROOT / "config"


@pytest.fixture
def config_dir() -> Path:
    return CONFIG_DIR


@pytest.fixture
def store(tmp_path):
    from cdss.store.sqlite_store import SQLiteStore
    s = SQLiteStore(tmp_path / "store.sqlite3", code_version="test")
    yield s
    s.close()


def live_kg_enabled() -> bool:
    return os.environ.get("CDSS_LIVE_KG_TESTS") == "1"
