# spoor Agent Integrations

`spoor` integrates natively with **Claude Code**, **Antigravity**, **Codex**, **OpenCode**, **Grok Build** (TUI + Desktop App), **Hermes Agent**, **Factory Droid**, **Gemini CLI**, **GitHub Copilot** (VS Code, CLI and JetBrains), **Devin** (Desktop, formerly Windsurf, and CLI), **Kiro**, and **Qwen Code**.

## Quick Start

Install the binary and auto-configure every detected agent (user scope):

```sh
# macOS / Linux
curl --proto '=https' --tlsv1.2 -fsSL https://raw.githubusercontent.com/Zozi96/spoor/main/install.sh | sh
spoor doctor
```

```powershell
# Windows (PowerShell 5.1+ / pwsh)
irm https://raw.githubusercontent.com/Zozi96/spoor/main/install.ps1 | iex
spoor doctor
```

Opt out of automatic agent configuration with `sh -s -- --no-setup` (or `SPOOR_NO_SETUP=1`), or skip starting the background daemon with `--no-daemon` (or `SPOOR_NO_DAEMON=1`).

Configure specific agents or a single project explicitly:

```sh
spoor setup --agent claude,codex,opencode --dry-run
spoor setup --agent all --scope project --dir /path/to/repo
spoor doctor --scope project --dir /path/to/repo
```

Opt in to the experimental `UserPromptSubmit` context hook for **Claude Code** and **Codex CLI** (off by default; applies only to those two agents):

```sh
spoor setup --agent claude,codex --prompt-context
```

Opt in to the ultra-short CLI snippet for subagents without MCP access (off by default so `d310fd3`'s ~600-token session saving in Claude Code stays intact):

```sh
spoor setup --agent claude --subagent-snippet
```

Remove integrations or uninstall everything:

```sh
spoor setup remove                           # remove recorded user-scope integrations
spoor setup remove --scope project -d .      # remove project-scope integrations
spoor uninstall --dry-run                    # preview binary + integration cleanup
spoor uninstall                              # remove binary, symlinks, and recorded integrations
spoor uninstall --keep-integrations          # remove only the binary and symlinks
```

## Guides

- **[Agent-Delegated Setup](agent-setup.md)** — Copy-paste prompt to let any coding agent install, configure, and verify `spoor`.
- **[Manual Setup Guide](manual-setup.md)** — Step-by-step manual configuration, marketplace/plugin install commands, and manual removal for all 12 agents.
- **[ADR-0003](../adr/0003-agent-integrations.md)** — Architecture decisions, state tracking, and module DAG.
- **[ADR-0007](../adr/0007-hooks-that-do-not-decide.md)** — Hook policy: when a search is redirected, and why a note never decides.

## Capability Matrix

| Agent | MCP (7 tools) | Skill | Rules | Before a tool call | Session start | Native Repo Bundle |
|---|---|---|---|---|---|---|
| **Claude Code** | `~/.claude.json` (`.mcp.json`) | `~/.claude/skills/spoor/` | Via MCP `instructions` | `Grep`, `Glob`, `Bash`, `Edit`/`MultiEdit`/`Write` | Warm, hot map, hint | `.claude-plugin/`, `.mcp.json`, `hooks/hooks.json`, `skills/` |
| **Antigravity** | Plugin `mcp_config.json` | Plugin `skills/spoor/` | Plugin `rules/AGENTS.md` | `run_command`, `grep_search`, `find_by_name`, edits | Warm, hot map, hint (`injectSteps`) | `integrations/antigravity/` (root `hooks.json`) |
| **Codex** | `config.toml` `[mcp_servers.spoor]` | `~/.codex/skills/spoor/` (`.agents/skills/`) | Managed block in `AGENTS.md` | `Bash`, `apply_patch` | Warm, hot map, hint | `plugin.json`, `mcp.json`, `.codex-plugin/`, `.agents/plugins/marketplace.json`, `hooks/codex-hooks.json` |
| **OpenCode** | `opencode.json(c)` (auto V2/V1; `codemode: false` in V2) | `skills/spoor/` | Via skill + MCP `instructions` | Searches, shell, edits and patches, via `plugins/spoor.js` (V1 and V2) | Warm, hot map, hint in the system prompt | `integrations/opencode/` (`package.json`, `index.js`) |
| **Grok Build** (TUI) | `~/.grok/config.toml` | `~/.grok/skills/spoor/` | `~/.grok/rules/spoor.md` | Shell, `grep`, edits | Warm only | — |
| **Grok Build** (Desktop, `~/.cursor/`) | `~/.cursor/mcp.json` | `~/.cursor/plugins/local/spoor/` | `.cursor/rules/spoor.mdc` in a project | Shell and `Grep` searches only | Warm, hot map, hint | `.cursor-plugin/`, `hooks/cursor-hooks.json` |
| **Hermes Agent** | `$HERMES_HOME/config.yaml` (`mcp_servers.spoor`) | `$HERMES_HOME/skills/spoor/` | Project `AGENTS.md` managed block | `search_files`, `terminal`, edits, via a zero-dependency Python plugin | Warm; tells spoor of a compaction | `integrations/hermes/` (`plugin.yaml`, `__init__.py`) |
| **Factory Droid** | `~/.factory/mcp.json` or `.factory/mcp.json` | `~/.factory/skills/spoor/` (`.factory/skills/`) | Managed block in `~/.factory/AGENTS.md` (project `AGENTS.md`) | Shell searches (`Execute`) at High autonomy, via `settings.local.json` | Warm, hot map, hint | — |
| **Gemini CLI** | `~/.gemini/settings.json` or `.gemini/settings.json` (`mcpServers.spoor`) | — | — | — | — | — |
| **GitHub Copilot** (VS Code / CLI / JetBrains) | `~/.copilot/mcp-config.json` (CLI), `.vscode/mcp.json` (`servers.spoor`, project), `~/.config/github-copilot/intellij/mcp.json` when present | — | — | — | — | — |
| **Devin** (Desktop, formerly Windsurf, and CLI) | `~/.config/devin/mcp_config.json` (`%APPDATA%\devin\` on Windows), `~/.codeium/windsurf/mcp_config.json` when that folder exists, or `.devin/mcp_config.json` | — | Project `.devin/rules/spoor.md` | — | — | — |
| **Kiro** | `~/.kiro/settings/mcp.json` or `.kiro/settings/mcp.json` | — | Project `.kiro/steering/spoor.md` | — | — | — |
| **Qwen Code** | `~/.qwen/settings.json` or `.qwen/settings.json` | — | — | — | — | — |

`CLAUDE_CONFIG_DIR`, `CODEX_HOME`, `GROK_HOME`, `HERMES_HOME` and `XDG_CONFIG_HOME` move the folders above, and setup follows them.

## What you still have to do

Setup prints the steps for Claude Code, Codex and Hermes Agent when they apply, and `spoor doctor` repeats them:

- **Claude Code: allow the tools.** Claude Code runs `grep` without asking, but asks before each spoor call until a rule allows it. Redirecting then would trade a search that runs for a prompt, so the hook leaves searches alone until spoor may run. In a terminal, `spoor setup` asks whether to add rules for the five tools that only read (`search_code`, `find_files`, `read_code`, `graph`, `workspace_changes`), and no is the default. `spoor setup --agent claude --allow-tools` adds them without asking, also in scripts; `--remove` takes them away. Rules passed with `--allowedTools` are not visible to the hook. With `--scope project`, Claude Code applies project `permissions.allow` only after you trust the workspace (for headless `claude -p`, pass `--allowedTools` or use user scope).
  - `Read(...)` deny rules do not apply to MCP tools. If you protect files with them, spoor can still read those files once it is allowed, unless git ignores them or they are hidden, and a call can lift both limits.
- **Codex: approve the hooks.** Codex skips new or changed hooks until you approve them in `/hooks`.
- **Factory Droid: allow the tools.** Depending on the session's autonomy level, Droid may ask before each spoor call. Approve them when it asks.
- **Hermes Agent, project scope:** Hermes loads plugins from a project only with `HERMES_ENABLE_PROJECT_PLUGINS=1`.

Install spoor in Claude Code or Codex through **either** the plugin or `spoor setup`. When the plugin is enabled, `spoor setup` skips that agent, and `spoor doctor` says when both are active.

## Hook Policy

- **Redirect only to an equivalent search.** In a repository with an **Index**, or with 500+ examinable files, the hook turns the agent's own search tools and standalone `rg`/`grep`/`egrep`/`fgrep`/`git grep`/`ag`/`ack`/`find`/`fd`/`fdfind` commands into the exact `search_code` or `find_files` call and `spoor` command. (In Claude Code, the hook is not called for `ag` and `ack`. In Factory Droid, it is called only for shell commands, and redirects them only at High autonomy, where the replacement runs without a prompt: Droid does not document the input of its own `Grep` and `Glob`.)
  - Patterns are translated: `grep 'a\|b'` becomes `a|b`, because grep reads basic regular expressions.
  - Scope is carried over: a tool that reads dotfiles gets `hidden`. The message says when ignored or generated files are left out, and which options add them.
- **Leave the rest alone.** The original call runs when spoor would read none of its files (`grep -r x node_modules`, `find . -name .env` without that file), when the pattern, a flag or a glob has no faithful equivalent (`-P`, `-v`, `-o`, `--replace`, back references, `find -path`), when it would also list folders (`find .`), and for single files, pipelines, redirections, command substitutions, non-recursive `grep` and malformed input.
- **Notes never decide.** Editing a **Definition** used in 15+ files, removing or renaming a referenced one, or deleting a referenced file adds a note for the model. The note carries no decision, so the agent's own permission check still applies. OpenCode and Hermes have no notes before a call; there the plugin adds it to that call's result. The Grok desktop app and Factory Droid have no place for one that the model reads, so they get none.
- **Non-mutating session start.** Never creates an **Index**. Warms the global daemon, attaches watched indexed repositories (including multi-root workspaces in Antigravity and Cursor), adds a short hot map if there is one, and suggests `spoor index` when an unindexed repository reaches 500+ searchable files. The home folder and the ones above it never count as one.
- **Opt-in prompt context (experimental).** `spoor setup --agent claude,codex --prompt-context` adds a `UserPromptSubmit` hook that injects a brief, verified-live `graph(mode="explore")` excerpt before the first turn when a prompt names a code symbol, path, or structural code question. It is off by default, never auto-indexes or starts the daemon, fails silently in under 5 ms for trivial prompts, unindexed repositories, a stopped daemon, or malformed input, and keeps warm latency under 10 ms. It carries only `additionalContext` (never `permissionDecision`, `decision`, or any control field). Re-running `spoor setup` without `--prompt-context` or running `spoor setup remove` removes it. It remains experimental and is not recommended by default until a paid paired A/B confirms a net benefit.
- **Opt-in subagent CLI snippet.** `spoor setup --subagent-snippet` writes a short (≤ 250 bytes) block with `spoor explore <sym>`, `spoor search` and `spoor files` into `CLAUDE.md` (Claude Code) and `AGENTS.md` (Codex, or project scope). It is off by default, wrapped in its own `<!-- spoor:subagent:start -->` / `<!-- spoor:subagent:end -->` markers so it never disturbs the managed rule block, and `spoor setup remove` / `spoor uninstall` delete only that block.
- **Claude/Grok deduplication:** When Claude Code hooks are invoked inside Grok (`GROK_HOOK_EVENT` set) and `${GROK_HOME:-$HOME/.grok}/hooks/spoor.json` exists, the Claude hook says nothing so hooks never fire twice.
- **100% offline & reversible:** All templates are embedded in the single `spoor` binary. Every file, directory, and shared config entry managed by `spoor setup` is tracked in `${SPOOR_STATE_DIR:-${XDG_STATE_HOME:-$HOME/.local/state}/spoor}/integrations.json` so `spoor setup remove` and `spoor uninstall` cleanly undo only what spoor added.
