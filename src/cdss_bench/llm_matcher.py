"""Semantic matcher backed by the Claude Code CLI in print mode (uses the logged-in subscription; no API key needed).

Each call is a fresh, stateless session: no tools, no MCP servers, no settings or CLAUDE.md, an empty working directory,
and a replacement system prompt. The model sees only the request text and the row catalogue (ids and topics, never answers).
"""
from __future__ import annotations

import glob
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from typing import Callable, Optional

from .disclosure import MatcherError, build_matcher_prompt, parse_matcher_reply

SYSTEM_PROMPT = ("You are a routing function inside a research benchmark. You never answer clinical questions. "
                 "You map one request to answer-bank row ids and reply with JSON only.")


def classify_failure(status: Optional[int], message: str) -> str:
    """Short reason code for a failed matcher call, from the CLI's status code and message."""
    low = (message or "").lower()
    if "usage limit" in low or "hit your limit" in low or "limit reached" in low or "out of extra usage" in low:
        return "usage_limit_reached"
    if status == 429 or "rate limit" in low:
        return "rate_limited"
    if status in (401, 403) or "login" in low or "authenticat" in low or "oauth" in low:
        return "not_logged_in"
    if status in (500, 502, 503, 529) or "overloaded" in low:
        return "service_unavailable"
    if "timeout" in low or "timed out" in low:
        return "timed_out"
    if status == 400 or "unsupported model" in low:
        return "request_rejected"
    return "matcher_call_failed"


def reply_is_valid(reply: str) -> bool:
    """A usable reply contains a JSON object with a `rows` list (which may be empty)."""
    m = re.search(r"\{.*\}", reply or "", re.S)
    try:
        return bool(m) and isinstance(json.loads(m.group(0)).get("rows"), list)
    except (json.JSONDecodeError, AttributeError):
        return False


def find_claude_cli() -> str:
    """CLAUDE_CLI env var, then PATH, then the binary bundled with the VS Code extension."""
    if os.environ.get("CLAUDE_CLI"):
        return os.environ["CLAUDE_CLI"]
    on_path = shutil.which("claude")
    if on_path:
        return on_path
    bundled = sorted(glob.glob(str(Path.home() / ".vscode/extensions/anthropic.claude-code-*/resources/native-binary/claude")))
    if bundled:
        return bundled[-1]
    raise FileNotFoundError("claude CLI not found; set CLAUDE_CLI")


class ClaudeCliMatcher:
    def __init__(self, model: str, effort: Optional[str] = None, cli: Optional[str] = None, timeout_s: int = 120,
                 retries: int = 1, prompt_builder: Callable[[str, list[dict]], str] = build_matcher_prompt,
                 system_prompt: str = SYSTEM_PROMPT) -> None:
        self.model, self.effort, self.timeout_s, self.retries = model, effort, timeout_s, retries
        self.prompt_builder, self.system_prompt = prompt_builder, system_prompt   # the same constrained call also serves the treatment classifier
        self.cli = cli or find_claude_cli()
        self.workdir = tempfile.mkdtemp(prefix="cdss_matcher_")      # empty: nothing to read even if a tool slipped through
        self.calls: list[dict] = []
        self._lock = threading.Lock()

    @property
    def label(self) -> str:
        return f"{self.model}@{self.effort or 'default'}"

    def _argv(self, prompt: str) -> list[str]:
        argv = [self.cli, "-p", prompt, "--model", self.model, "--tools", "", "--strict-mcp-config", "--setting-sources", "",
                "--system-prompt", self.system_prompt, "--output-format", "json", "--no-session-persistence"]
        if self.effort:
            argv += ["--effort", self.effort]
        return argv

    def describe(self) -> dict:
        """What to record in a run manifest so the matcher can be reproduced exactly."""
        try:
            version = subprocess.run([self.cli, "--version"], capture_output=True, text=True, timeout=30).stdout.strip()
        except (OSError, subprocess.TimeoutExpired):
            version = "unknown"
        template = self.system_prompt + "\n" + self.prompt_builder("{request}", [])
        return {"kind": "claude_cli", "model": self.model, "effort": self.effort, "cli_version": version,
                "prompt_sha256": hashlib.sha256(template.encode()).hexdigest(), "retries": self.retries}

    def __call__(self, text: str, catalogue: list[dict]) -> list[str]:
        """Return the row ids the model chose. Raises MatcherError when no usable reply could be obtained: a failed call
        must never be mistaken for "no row fits", because that would send the default answer for a question the case
        does answer."""
        prompt = self.prompt_builder(text, catalogue)
        record: dict = {"text": text, "model": self.model, "effort": self.effort}
        out: dict = {}
        failure: Optional[tuple[str, str]] = None
        for attempt in range(self.retries + 1):
            t0 = time.time()
            failure = None
            try:
                proc = subprocess.run(self._argv(prompt), cwd=self.workdir, capture_output=True, text=True, timeout=self.timeout_s)
                out = json.loads(proc.stdout) if proc.stdout.strip().startswith("{") else {"is_error": True, "result": proc.stderr[-500:]}
            except subprocess.TimeoutExpired:
                out = {"is_error": True, "result": f"timed out after {self.timeout_s} s"}
            except json.JSONDecodeError as exc:
                out = {"is_error": True, "result": f"unreadable CLI output: {exc}"}
            record.update(attempt=attempt, wall_s=round(time.time() - t0, 2))
            message = str(out.get("result") or "")
            if out.get("is_error"):
                failure = (classify_failure(out.get("api_error_status"), message), message[:500])
                if failure[0] in ("usage_limit_reached", "not_logged_in", "request_rejected"):
                    break                                   # retrying cannot help
            elif not reply_is_valid(message):
                failure = ("malformed_reply", message[:500])
            else:
                break
        if failure:
            record.update(is_error=True, failure_reason=failure[0], raw=out.get("result"))
            with self._lock:
                self.calls.append(record)
            raise MatcherError(failure[0], failure[1])
        ids, rejected = parse_matcher_reply(out.get("result", ""), {c["id"] for c in catalogue})
        usage = out.get("usage") or {}
        record.update(raw=out.get("result"), ids=ids, rejected=rejected, is_error=bool(out.get("is_error")),
                      cost_usd=out.get("total_cost_usd"), input_tokens=usage.get("input_tokens"),
                      output_tokens=usage.get("output_tokens"),
                      thinking_tokens=(usage.get("output_tokens_details") or {}).get("thinking_tokens"),
                      resolved_models=sorted((out.get("modelUsage") or {}).keys()))
        with self._lock:
            self.calls.append(record)
        return ids + rejected          # the session separates accepted from rejected and logs both
