---
description: "Native spoor integrations for Claude Code, Antigravity, Codex, OpenCode, Grok Build, Hermes, Factory Droid, Gemini CLI, GitHub Copilot, Devin, Kiro, and Qwen Code: setup, doctor, remove, and hook policy."
sidebar_position: 7
---

# Integrations

One binary wires spoor into twelve coding agents, fully offline:

| Agent | What gets installed |
|---|---|
| **Claude Code** | MCP entry in `~/.claude.json`, hooks in `~/.claude/settings.json`, skill |
| **Antigravity** | Self-contained plugin under `~/.gemini/config/plugins/spoor/` (manifest, hooks, skill, rules) |
| **Codex** | `[mcp_servers.spoor]` in `config.toml`, `hooks.json`, skill, managed `AGENTS.md` block |
| **OpenCode** | Plugin + MCP entry; auto-detects V2 (`mcp.servers`) vs V1 (`mcp`) config shapes, handles `opencode.jsonc` |
| **Grok Build** | TUI config under `~/.grok/`, plus the Cursor-based desktop app under `~/.cursor/` when present |
| **Hermes Agent** | Zero-dependency Python plugin, `mcp_servers.spoor` + `plugins.enabled` in `config.yaml`, skill |
| **Factory Droid** | MCP entry in `~/.factory/mcp.json`, hooks in `~/.factory/settings.local.json`, skill, managed `AGENTS.md` block |
| **Gemini CLI** | MCP entry in `~/.gemini/settings.json` |
| **GitHub Copilot** (VS Code, CLI, JetBrains) | MCP entry in `~/.copilot/mcp-config.json`, `.vscode/mcp.json` in a project, and the JetBrains `mcp.json` when present |
| **Devin** (Desktop, formerly Windsurf, and CLI) | MCP entry in `~/.config/devin/mcp_config.json`, also in `~/.codeium/windsurf/mcp_config.json` when that folder exists, plus `.devin/mcp_config.json` and a rule in a project |
| **Kiro** | MCP entry in `~/.kiro/settings/mcp.json`, plus a steering file in a project |
| **Qwen Code** | MCP entry in `~/.qwen/settings.json` |

```sh
spoor setup                                   # every detected agent, user scope
spoor setup --agent claude,opencode           # a subset
spoor setup --scope project                   # into the current project instead
spoor setup --dry-run                         # show every file that would change
spoor setup --agent claude --allow-tools      # also allow the read-only tools in Claude Code
spoor setup --agent claude --subagent-snippet # short CLI hint for subagents without MCP
spoor doctor                                  # audit all installed integrations
spoor setup remove                            # undo exactly what setup recorded
```

## Safety properties

- **Non-destructive edits**: JSON/JSONC, TOML, YAML, and Markdown configs
  are merged, not replaced. A config that cannot be read or decoded is
  never overwritten: setup fails that agent and leaves the file untouched.
- **Idempotent**: running setup twice produces the same files.
- **Tracked**: every created file and modified config is recorded in
  `integrations.json`, so `spoor setup remove` and `spoor uninstall` undo only
  spoor's own changes.
- **Hooks fail open**: whatever the hook does not recognize, or cannot
  replace with an equivalent search, runs untouched.
- **Hooks do not decide**: a note about an edit or a delete never
  approves it. Your agent asks for permission as it would without spoor.

## What the hooks do

The first seven agents in the table have hooks or a plugin; the other five use
spoor through MCP alone.

<HookFigure />

| Event | Behavior |
|---|---|
| Before a search | In a repo with an index, or with 500+ examinable files, sends the agent's own search tools and standalone `rg`, `grep`, `egrep`, `fgrep`, `git grep`, `ag`, `ack`, `find` and `fd` commands to spoor, when spoor finds what they would find |
| Before an edit or a delete | Adds a note when the definition is used in 15+ files, or when something still refers to what goes away |
| Session start | Warms the daemon and attaches watched repos when an index exists; starts background indexing for a new linked worktree of an indexed, watched main checkout (announced, opt out with `SPOOR_WORKTREE_INDEX=0` or `spoor index drop`); suggests `spoor index` on large unindexed repos |
| Subagent start (Claude Code) | In an indexed repository, tells the subagent to pass `session="agent-<id>"` on `search_code`, `read_code`, and `graph` calls over the shared MCP connection; silent without an index or safe `agent_id` |

Factory Droid sends only shell commands, and only when the session runs at High
autonomy. It gets no notes, because it has no place for one that the model reads.

Pipelines, single-file searches, flags or patterns without an
equivalent, and searches of ignored or generated folders run as they are.

`spoor setup --agent claude,codex --prompt-context` adds one more hook, off by
default and experimental: when a prompt names a symbol or a path, it adds a short
excerpt from the code graph. In our tests it did not lower the cost, so it is not
recommended by default.

## Steps that only you can take

- **Claude Code** asks before each spoor call until a rule allows it, and
  until then the hook leaves searches with `Grep`. In a terminal,
  `spoor setup` asks whether to allow the five tools that only read, and no
  is the default. Without a terminal it does not ask: run
  `spoor setup --agent claude --allow-tools`.
  `Read(...)` deny rules do not apply to MCP tools, so spoor could then
  read a file that such a rule protects. With `--scope project`, Claude Code
  applies project `permissions.allow` only after you trust the workspace
  (for headless `claude -p`, pass `--allowedTools` or use user scope).
- **Codex** skips new hooks until you approve them in `/hooks`.
- **Devin** asks before each MCP call until you allow the tool or the server.
- **Factory Droid** may ask before each spoor call, depending on the
  session's autonomy level.
- **Hermes Agent** loads plugins from a project only with
  `HERMES_ENABLE_PROJECT_PLUGINS=1`.

Repo-side plugin and marketplace manifests for the first six agents also
ship in the repository itself, if you prefer installing from a checkout:

```sh
claude plugin marketplace add Zozi96/spoor && claude plugin install spoor@spoor
codex plugin marketplace add Zozi96/spoor && codex plugin add spoor@spoor
npx skills add Zozi96/spoor
```

In Claude Code and Codex, use the plugin or `spoor setup`, not both.

Further reading in the repo:
[capability matrix](https://github.com/Zozi96/spoor/blob/main/docs/integrations/README.md),
[agent-delegated setup](https://github.com/Zozi96/spoor/blob/main/docs/integrations/agent-setup.md),
[manual setup](https://github.com/Zozi96/spoor/blob/main/docs/integrations/manual-setup.md),
[ADR-0003](https://github.com/Zozi96/spoor/blob/main/docs/adr/0003-agent-integrations.md),
[ADR-0007](https://github.com/Zozi96/spoor/blob/main/docs/adr/0007-hooks-that-do-not-decide.md).
