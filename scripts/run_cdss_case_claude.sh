#!/bin/sh
# Development-case runner on Claude Code. Mirrors run_cdss_case.sh (Codex) with Claude's own restriction flags:
#   --strict-mcp-config      only the cdss-kg server from scripts/cdss_mcp_claude.json is loaded
#   --disallowedTools        no web, no shell, no file access, no subagents, no browser
#   --setting-sources ""     no user/project settings, hooks, plugins or CLAUDE.md
#   cwd = empty scratch dir  nothing in the repository is reachable even if a tool slipped through
# Usage: scripts/run_cdss_case_claude.sh [model]      (default: haiku; also sonnet | opus | a full model id)
set -eu

repo_dir=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
model=${1:-haiku}

if command -v claude >/dev/null 2>&1; then
  claude_bin=$(command -v claude)
else
  claude_bin=$(find "${HOME}/.vscode/extensions" -path '*/anthropic.claude-code-*/resources/native-binary/claude' -type f 2>/dev/null | sort -V | tail -n 1)
fi
if [ -z "${claude_bin}" ] || [ ! -x "${claude_bin}" ]; then
  echo "Claude Code binary not found. Install the CLI or the VS Code extension." >&2
  exit 1
fi

scratch=$(mktemp -d "${TMPDIR:-/tmp}/cdss-case.XXXXXX")
cd "${scratch}"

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

exec "${claude_bin}" \
  --model "${model}" \
  --mcp-config "${repo_dir}/scripts/cdss_mcp_claude.json" \
  --strict-mcp-config \
  --setting-sources "" \
  --disallowedTools "WebSearch,WebFetch,Bash,Read,Edit,Write,NotebookEdit,Glob,Grep,Agent,Task,TodoWrite,Skill,EnterPlanMode,ExitPlanMode,EnterWorktree,ExitWorktree,Workflow,CronCreate,CronDelete,CronList,ScheduleWakeup,SendMessage,ListAgents,Monitor,ToolSearch" \
  --permission-mode acceptEdits \
  -- \
  "${prompt}"
