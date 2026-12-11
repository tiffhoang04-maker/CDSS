"""A multi-turn headless session with the model under test, through the Claude Code CLI.

Each turn is one `claude -p` call; later turns resume the same session id, so the model keeps its own conversation.
The session is confined by its launch settings, not by its instructions: built-in tools off, only the MCP servers named
in `mcp_config` (none for the LLM-only arm), no settings files, a fresh empty working directory, a replacement system
prompt. The first turn's startup report is checked against that and the run refuses to continue if it does not match.
"""
from __future__ import annotations

import json
import subprocess
import tempfile
import time
from dataclasses import asdict, dataclass, field
from typing import Optional

from .llm_matcher import classify_failure, find_claude_cli


class TestedModelError(RuntimeError):
    """The model under test could not complete a turn (usage limit, timeout, launch not confined...)."""
    __test__ = False

    def __init__(self, reason: str, detail: str = "") -> None:
        super().__init__(f"{reason}: {detail}" if detail else reason)
        self.reason, self.detail = reason, detail


@dataclass
class Turn:
    text: str                                   # the model's final message for this turn
    tool_calls: list[dict] = field(default_factory=list)     # {name, input, is_error, result (truncated)}
    assistant_texts: list[str] = field(default_factory=list)
    cost_usd: float = 0.0
    usage: dict = field(default_factory=dict)
    wall_s: float = 0.0
    permission_denials: list = field(default_factory=list)

    def as_dict(self) -> dict:
        return asdict(self)


class ClaudeSession:
    def __init__(self, model: str, system_prompt: str, effort: Optional[str] = None, mcp_config: Optional[str] = None,
                 allowed_tool_prefix: Optional[str] = None, cli: Optional[str] = None, timeout_s: int = 900) -> None:
        self.model, self.system_prompt, self.effort = model, system_prompt, effort
        self.mcp_config, self.allowed_tool_prefix = mcp_config, allowed_tool_prefix
        self.cli = cli or find_claude_cli()
        self.timeout_s = timeout_s
        self.workdir = tempfile.mkdtemp(prefix="cdss_run_")     # fresh and empty for every run
        self.session_id: Optional[str] = None
        self.startup: Optional[dict] = None
        self.total_cost_usd = 0.0
        self.turns = 0

    def _argv(self) -> list[str]:
        argv = [self.cli, "-p", "--model", self.model, "--tools", "", "--strict-mcp-config", "--setting-sources", "",
                "--system-prompt", self.system_prompt, "--output-format", "stream-json", "--verbose"]
        if self.mcp_config:
            argv += ["--mcp-config", self.mcp_config, "--allowedTools", self.allowed_tool_prefix.rstrip("_")]
        if self.effort:
            argv += ["--effort", self.effort]
        if self.session_id:
            argv += ["--resume", self.session_id]
        return argv

    def _check_confinement(self, init: dict) -> None:
        tools = init.get("tools") or []
        servers = [(s.get("name"), s.get("status")) for s in init.get("mcp_servers") or []]
        if not self.mcp_config:
            if tools or servers:
                raise TestedModelError("launch_not_confined", f"LLM-only session started with tools {tools} and servers {servers}")
            return
        stray = [t for t in tools if not t.startswith(self.allowed_tool_prefix)]
        if stray or not tools:
            raise TestedModelError("launch_not_confined", f"unexpected tools {stray or 'none loaded'}")
        if any(status != "connected" for _, status in servers) or len(servers) != 1:
            raise TestedModelError("server_not_connected", f"MCP servers: {servers}")

    def send(self, text: str) -> Turn:
        """Send one message and return the model's turn. The message goes in on stdin, so its content is never parsed
        as a command-line option."""
        t0 = time.time()
        try:
            proc = subprocess.run(self._argv(), input=text, cwd=self.workdir, capture_output=True, text=True, timeout=self.timeout_s)
        except subprocess.TimeoutExpired:
            raise TestedModelError("timed_out", f"no reply within {self.timeout_s} s") from None
        turn = Turn(text="", wall_s=round(time.time() - t0, 1))
        pending: dict[str, dict] = {}
        result = None
        for line in proc.stdout.splitlines():
            try:
                ev = json.loads(line)
            except json.JSONDecodeError:
                continue
            kind = ev.get("type")
            if kind == "system" and ev.get("subtype") == "init":
                self.session_id = self.session_id or ev.get("session_id")
                init = {k: ev.get(k) for k in ("tools", "mcp_servers", "model", "claude_code_version", "permissionMode")}
                if self.startup is None:
                    self._check_confinement(init)
                    self.startup = init
            elif kind == "assistant":
                for block in (ev.get("message") or {}).get("content") or []:
                    if block.get("type") == "text" and block.get("text", "").strip():
                        turn.assistant_texts.append(block["text"])
                    elif block.get("type") == "tool_use":
                        call = {"name": block.get("name"), "input": block.get("input"), "is_error": None, "result": None}
                        pending[block.get("id")] = call
                        turn.tool_calls.append(call)
            elif kind == "user":
                content = (ev.get("message") or {}).get("content")
                for block in content if isinstance(content, list) else []:
                    if isinstance(block, dict) and block.get("type") == "tool_result" and block.get("tool_use_id") in pending:
                        call = pending[block["tool_use_id"]]
                        call["is_error"] = bool(block.get("is_error"))
                        body = block.get("content")
                        body = " ".join(b.get("text", "") for b in body if isinstance(b, dict)) if isinstance(body, list) else str(body)
                        call["result"] = body[:4000]
            elif kind == "result":
                result = ev
        if result is None:
            raise TestedModelError(classify_failure(None, proc.stderr[-500:]), (proc.stderr or "no output from the CLI")[-500:])
        # The CLI reports a running total for a resumed session, not the cost of this turn alone.
        reported = float(result.get("total_cost_usd") or 0.0)
        turn.cost_usd = reported - self.total_cost_usd if reported >= self.total_cost_usd else reported
        turn.usage = result.get("usage") or {}
        turn.permission_denials = result.get("permission_denials") or []
        if result.get("is_error"):
            message = str(result.get("result") or "")
            raise TestedModelError(classify_failure(result.get("api_error_status"), message), message[:500])
        turn.text = str(result.get("result") or "") or (turn.assistant_texts[-1] if turn.assistant_texts else "")
        self.total_cost_usd += turn.cost_usd
        self.turns += 1
        return turn
