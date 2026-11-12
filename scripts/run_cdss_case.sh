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

# CDSS_CASE_MODE selects the protocol: interactive_simulation (default; request-driven disclosure) or retrospective_benchmark
# (staged disclosure by the user, for development).
mode=${CDSS_CASE_MODE:-interactive_simulation}
base="Before anything else, read and follow the cdss-kg server prompt clinical_host_instructions. Use only the cdss-kg MCP tools and the facts I provide in the conversation: no web search, apps, connectors, browser tools, shell commands, repository files, or other MCP servers. Treat this as a new patient unless I explicitly identify an existing patient."
case "${mode}" in
  interactive_simulation)
    prompt="${base} This is an interactive case: open the encounter with mode interactive_simulation. After the opening presentation I will answer only what you request with information_request (rule 18)." ;;
  retrospective_benchmark)
    prompt="${base} I will disclose the case in phases and reveal each answer only after you have committed yours (rule 14)." ;;
  *)
    echo "CDSS_CASE_MODE must be interactive_simulation or retrospective_benchmark" >&2; exit 1 ;;
esac

exec "${codex_bin}" \
  --no-daemon \
  --disable apps \
  --disable browser_use \
  --disable browser_use_external \
  -c 'mcp_servers.node_repl.enabled=false' \
  -c 'plugins."browser@openai-bundled".enabled=false' \
  -C "$repo_dir" \
  "${prompt}"
