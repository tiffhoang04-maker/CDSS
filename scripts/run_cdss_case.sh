#!/bin/sh
set -eu

repo_dir=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)

if command -v codex >/dev/null 2>&1; then
  codex_bin=$(command -v codex)
else
  codex_bin=$(find "${HOME}/.vscode/extensions" -path '*/openai.chatgpt-*/bin/macos-aarch64/codex' -type f 2>/dev/null | sort | tail -n 1)
fi

if [ -z "${codex_bin}" ] || [ ! -x "${codex_bin}" ]; then
  echo "Codex CLI not found. Install/enable the OpenAI ChatGPT VS Code extension or add codex to PATH." >&2
  exit 1
fi

exec "${codex_bin}" \
  --no-daemon \
  --disable apps \
  --disable browser_use \
  --disable browser_use_external \
  -c 'mcp_servers.node_repl.enabled=false' \
  -c 'plugins."browser@openai-bundled".enabled=false' \
  -C "$repo_dir" \
  "For this clinical development-case session, use only the cdss-kg MCP tools and facts I provide in the conversation. Do not use web search, apps, connectors, browser tools, shell commands, repository files, or other MCP servers. Treat this as a new patient unless I explicitly identify an existing patient. Read and follow the server's clinical_host_instructions prompt, persist the encounter, and record every disclosed fact before reasoning. I will disclose the case in phases: presentation and examination, then diagnostic results, then the reported treatment, then the outcome. Never ask me what treatment was given or how the case turned out. After the diagnostic results, retrieve KG treatments, run readiness, call rx_recommend or explicitly defer/escalate, propose monitoring or state a monitoring gap, and call plan_commit; tell me when the plan is committed and I will then disclose the reported course. Record the reported course as treatment_report and outcome_report observations. Finish with case_finalize, then encounter_close, and tell me when the case completion criteria are met."
