"""Settings loaded from the process environment and an optional .env file.

Secrets never leave this module except as driver arguments. Nothing here is logged.
Search order for the env file: $CDSS_ENV_FILE, ./.env, ./cdss_mcp_server/.env (legacy
location kept only because it holds the local Neo4j connection settings)."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from dotenv import dotenv_values

ENV_SEARCH_ORDER = (".env", "cdss_mcp_server/.env")


def _find_env_file(explicit: Optional[str] = None) -> Optional[Path]:
    if explicit:
        p = Path(explicit)
        return p if p.exists() else None
    env = os.environ.get("CDSS_ENV_FILE")
    if env and Path(env).exists():
        return Path(env)
    for cand in ENV_SEARCH_ORDER:
        p = Path(cand)
        if p.exists():
            return p
    return None


def _strip_inline_comment(v: Optional[str]) -> Optional[str]:
    if v is None:
        return None
    return v.split(" #", 1)[0].strip()


@dataclass
class Settings:
    neo4j_uri: str = "neo4j://127.0.0.1:7687"
    neo4j_username: str = "neo4j"
    neo4j_password: str = field(default="", repr=False)
    neo4j_database: str = "integrated2"
    # Optional dedicated read-only account (least privilege). If unset, live
    # no-write enforcement is reported as NOT VERIFIED, never as passed.
    neo4j_ro_username: Optional[str] = None
    neo4j_ro_password: Optional[str] = field(default=None, repr=False)
    store_path: str = "var/cdss_store.sqlite3"
    config_dir: str = "config"
    kg_version_label: str = "integrated2-unlabelled"
    query_timeout_s: float = 10.0
    max_rows: int = 500
    env_file_used: Optional[str] = None

    @property
    def has_readonly_account(self) -> bool:
        return bool(self.neo4j_ro_username and self.neo4j_ro_password)


def load_settings(env_file: Optional[str] = None) -> Settings:
    path = _find_env_file(env_file)
    file_vals = {k: _strip_inline_comment(v) for k, v in dotenv_values(path).items()} if path else {}

    def get(key: str, default=None):
        return os.environ.get(key, file_vals.get(key, default))

    s = Settings(
        neo4j_uri=get("NEO4J_URI", "neo4j://127.0.0.1:7687"),
        neo4j_username=get("NEO4J_USERNAME", "neo4j"),
        neo4j_password=get("NEO4J_PASSWORD", "") or "",
        neo4j_database=get("NEO4J_DATABASE", "integrated2"),
        neo4j_ro_username=get("NEO4J_RO_USERNAME"),
        neo4j_ro_password=get("NEO4J_RO_PASSWORD"),
        store_path=get("CDSS_STORE_PATH", "var/cdss_store.sqlite3"),
        config_dir=get("CDSS_CONFIG_DIR", "config"),
        kg_version_label=get("CDSS_KG_VERSION_LABEL", "integrated2-unlabelled"),
        query_timeout_s=float(get("CDSS_QUERY_TIMEOUT_S", "10")),
        max_rows=int(get("CDSS_MAX_ROWS", "500")),
        env_file_used=str(path) if path else None,
    )
    return s
