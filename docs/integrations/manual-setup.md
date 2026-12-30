# Manual Setup Guide

This guide walks through configuring `spoor` manually for each of the 11 supported agents, without running `spoor setup`.

> Replace `/ABS/PATH/TO/spoor` with the actual absolute path (`command -v spoor`). Desktop apps often ignore your shell's `PATH`.

## Prerequisites

Install the binary without running auto-setup:

```sh
curl --proto '=https' --tlsv1.2 -fsSL https://raw.githubusercontent.com/Zozi96/spoor/main/install.sh | sh -s -- --no-setup
command -v spoor && spoor --version
```

Or build from source with Clang 16+ and **Blood 0.0.26** (exact pin):

```sh
git clone https://github.com/Zozi96/spoor && cd spoor
./build.sh
ln -s "$PWD/spoor" ~/.local/bin/spoor
```

---

## 1. Claude Code

### Option A: Marketplace / Plugin

This repository ships `.claude-plugin/plugin.json`, `.claude-plugin/marketplace.json`, `.mcp.json`, `hooks/hooks.json`, and `skills/spoor/`.

```sh
claude plugin marketplace add Zozi96/spoor
claude plugin install spoor@spoor
```

### Option B: Standalone Manual Config

1. **MCP server** (`~/.claude.json` or project `.mcp.json`):
   ```sh
   claude mcp add --scope user spoor -- /ABS/PATH/TO/spoor mcp
   ```
   Or JSON:
   ```json
   {
     "mcpServers": {
       "spoor": { "command": "/ABS/PATH/TO/spoor", "args": ["mcp"] }
     }
   }
   ```
2. **Hooks** (merge into `~/.claude/settings.json` or project `.claude/settings.json`):
   Copy the `"hooks"` object from [`hooks/hooks.json`](../../hooks/hooks.json) and replace `spoor` with `'/ABS/PATH/TO/spoor'`.
3. **Skill**: Copy `skills/spoor/` to `~/.claude/skills/spoor/` (or `.claude/skills/spoor/`), or run `npx skills add Zozi96/spoor`.
4. **Allow rules** (optional, `permissions.allow` in the same `settings.json`): Claude Code asks before each spoor call until a rule allows it, and the hook redirects searches only once one does.
   ```json
   ["mcp__spoor__search_code", "mcp__spoor__find_files", "mcp__spoor__read_code", "mcp__spoor__graph", "mcp__spoor__workspace_changes"]
   ```
   With the plugin (option A), the names start with `mcp__plugin_spoor_spoor__`. `Read(...)` deny rules do not apply to MCP tools.

Use option A or option B, not both: with both, every hook runs twice. If `CLAUDE_CONFIG_DIR` is set, use that folder in place of `~/.claude`, and the `.claude.json` inside it.

**Removal:** Remove the `spoor` entry from `mcpServers`, remove the `spoor hook` handlers from `settings.json`, and delete `skills/spoor/` and, from versions up to 0.3.4, `rules/spoor.md` (or run `claude plugin uninstall spoor@spoor`).

---

## 2. Antigravity

Antigravity loads native plugins from `~/.gemini/config/plugins/<name>/` (user scope) or `.agents/plugins/<name>/` (project scope). Native plugins **must** keep `hooks.json` at the plugin root.

1. Copy the self-contained bundle:
   ```sh
   mkdir -p ~/.gemini/config/plugins
   cp -r integrations/antigravity ~/.gemini/config/plugins/spoor
   ```
   (For project scope, copy into `.agents/plugins/spoor`.)
2. Replace `"spoor"` with `"/ABS/PATH/TO/spoor"` in:
   - `~/.gemini/config/plugins/spoor/mcp_config.json`
   - `~/.gemini/config/plugins/spoor/hooks.json`
3. Restart Antigravity (or reload plugins).

**Removal:** Delete `~/.gemini/config/plugins/spoor/` (or `.agents/plugins/spoor/`).

---

## 3. Codex

### Option A: Marketplace / Plugin

This repo includes `.codex-plugin/plugin.json`, `.agents/plugins/marketplace.json`, `plugin.json` (Agent Plugins 1.0), `mcp.json`, `.mcp.json`, `hooks/codex-hooks.json`, and `skills/spoor/`.

```sh
codex plugin marketplace add Zozi96/spoor
codex plugin add spoor@spoor
```

### Option B: Standalone Manual Config

1. **MCP server** (add to `~/.codex/config.toml` or project `.codex/config.toml`):
   ```toml
   [mcp_servers.spoor]
   command = "/ABS/PATH/TO/spoor"
   args = ["mcp"]
   ```
   (Or run `codex mcp add spoor -- /ABS/PATH/TO/spoor mcp`.)
2. **Hooks** (merge into `~/.codex/hooks.json` or `.codex/hooks.json`):
   Copy [`hooks/codex-hooks.json`](../../hooks/codex-hooks.json) and replace `spoor` with `'/ABS/PATH/TO/spoor'`.
3. **Skill**: Copy `skills/spoor/` to `~/.codex/skills/spoor/` (or project `.agents/skills/spoor/`).
4. **Rule block**: Append the contents of `integrations/antigravity/rules/AGENTS.md` inside `<!-- spoor:start -->` / `<!-- spoor:end -->` markers in `~/.codex/AGENTS.md` (or project `AGENTS.md`).

With either option, open `/hooks` in Codex and approve the spoor hooks: Codex skips them until then.

**Removal:** Delete `[mcp_servers.spoor]` from `config.toml`, remove `spoor hook` entries from `hooks.json`, delete `skills/spoor/`, and remove the `<!-- spoor:start --> ... <!-- spoor:end -->` block from `AGENTS.md`.

---

## 4. OpenCode

1. **Plugin**: Copy `integrations/opencode/index.js` to `~/.config/opencode/plugins/spoor.js` (or project `.opencode/plugins/spoor.js`). OpenCode V1 and V2 load it from there without an entry in the config. In it, replace `"spoor"` in `const SPOOR_BIN = process.env.SPOOR_BIN || "spoor";` with your absolute binary path.
2. **Config** (`~/.config/opencode/opencode.json` or `opencode.jsonc`; project `opencode.json`):
   - **V2 schema (default):**
     ```json
     {
       "mcp": {
         "servers": {
           "spoor": {
             "type": "local",
             "command": ["/ABS/PATH/TO/spoor", "mcp"],
             "codemode": false
           }
         }
       }
     }
     ```
   - **V1 schema (legacy):**
     ```json
     {
       "mcp": {
         "spoor": {
           "type": "local",
           "command": ["/ABS/PATH/TO/spoor", "mcp"],
           "enabled": true
         }
       }
     }
     ```
3. **Skill**: Copy `skills/spoor/` to `~/.config/opencode/skills/spoor/` (or `.opencode/skills/spoor/`).

**Removal:** Remove `spoor` from `mcp.servers` (or `mcp`), and delete `plugins/spoor.js` and `skills/spoor/`.

---

## 5. Grok Build (TUI + Desktop App)

### TUI (`~/.grok/` or `$GROK_HOME`, project `.grok/`)

1. **MCP server** (`~/.grok/config.toml`):
   ```toml
   [mcp_servers.spoor]
   command = "/ABS/PATH/TO/spoor"
   args = ["mcp"]
   ```
   (Or `grok mcp add spoor -- /ABS/PATH/TO/spoor mcp`.)
2. **Hooks** (`~/.grok/hooks/spoor.json`):
   ```json
   {
     "hooks": {
       "PreToolUse": [
         {
           "matcher": "Bash|Grep|Glob|glob_file_search|Edit|edit_file|Write",
           "hooks": [
             { "type": "command", "command": "'/ABS/PATH/TO/spoor' hook pre-tool --agent grok", "timeout": 5 }
           ]
         }
       ],
       "SessionStart": [
         {
           "hooks": [
             { "type": "command", "command": "'/ABS/PATH/TO/spoor' hook session-start --agent grok", "timeout": 10 }
           ]
         }
       ]
     }
   }
   ```
3. **Skill**: Copy `skills/spoor/` to `~/.grok/skills/spoor/`.
4. **Rule**: Copy `integrations/antigravity/rules/AGENTS.md` to `~/.grok/rules/spoor.md`.

### Desktop App / Agents Window (`~/.cursor/`, when installed)

1. Add `spoor` to `~/.cursor/mcp.json`.
2. Merge [`hooks/cursor-hooks.json`](../../hooks/cursor-hooks.json) into `~/.cursor/hooks.json`, replacing `spoor` with `'/ABS/PATH/TO/spoor'`. The desktop app has its own hook format; Claude Code's does not work there.
3. For project scope inside a repo using `.cursor/`, add `.cursor/mcp.json` and `.cursor/rules/spoor.mdc`.

> **Deduplication:** Grok also reads Claude Code hooks automatically. When `${GROK_HOME:-$HOME/.grok}/hooks/spoor.json` exists and `GROK_HOOK_EVENT` is set, the Claude hook exits silently so hooks do not fire twice.

**Removal:** Remove `[mcp_servers.spoor]` from `config.toml`, delete `hooks/spoor.json`, `skills/spoor/`, `rules/spoor.md`, and any `~/.cursor/plugins/local/spoor/` / `~/.cursor/mcp.json` / `~/.cursor/hooks.json` entries.

---

## 6. Hermes Agent

Hermes runs the zero-dependency Python plugin across CLI, TUI, and gateway surfaces (avoiding surface gaps of shell hooks).

1. **Plugin**: Copy `integrations/hermes/` (`plugin.yaml`, `__init__.py`) to `$HERMES_HOME/plugins/spoor/` (default `~/.hermes/plugins/spoor/`, project `.hermes/plugins/spoor/`). In `__init__.py`, replace `"spoor"` in `SPOOR_BIN = os.environ.get("SPOOR_BIN", "spoor")` with your absolute binary path.
2. **Config** (merge into `$HERMES_HOME/config.yaml`):
   ```yaml
   mcp_servers:
     spoor:
       command: "/ABS/PATH/TO/spoor"
       args:
         - "mcp"

   plugins:
     enabled:
       - spoor
   ```
3. **Skill**: Copy `skills/spoor/` to `$HERMES_HOME/skills/spoor/`.
   In a project (`.hermes/plugins/spoor/`), Hermes loads the plugin only with `HERMES_ENABLE_PROJECT_PLUGINS=1` in its environment.
4. **Project rules (optional)**: Add `integrations/antigravity/rules/AGENTS.md` inside `<!-- spoor:start -->` / `<!-- spoor:end -->` markers in the repo's `AGENTS.md`.

**Removal:** Remove `spoor:` under `mcp_servers:` and `- spoor` under `plugins.enabled:` in `config.yaml`, then delete `plugins/spoor/` and `skills/spoor/`.

---

## 7. Gemini CLI

1. **MCP server** (`~/.gemini/settings.json` for user scope, `.gemini/settings.json` for project scope):
   ```json
   {
     "mcpServers": {
       "spoor": { "command": "/ABS/PATH/TO/spoor", "args": ["mcp"] }
     }
   }
   ```
   Detection checks `settings.json` or a `gemini` binary on `PATH`; Antigravity's `~/.gemini/config` and `~/.gemini/antigravity` folders alone do not count as Gemini CLI.

**Removal:** Remove the `spoor` entry from `mcpServers` in `settings.json`.

---

## 8. GitHub Copilot (VS Code / CLI / JetBrains)

1. **Copilot CLI user scope** (`~/.copilot/mcp-config.json`):
   ```json
   { "mcpServers": { "spoor": { "command": "/ABS/PATH/TO/spoor", "args": ["mcp"] } } }
   ```
2. **VS Code project scope** (`.vscode/mcp.json`):
   ```json
   {
     "servers": {
       "spoor": { "type": "stdio", "command": "/ABS/PATH/TO/spoor", "args": ["mcp"] }
     }
   }
   ```
3. **JetBrains Copilot** (`~/.config/github-copilot/intellij/mcp.json`, when that folder exists) uses the same `servers.spoor` shape as VS Code.

**Removal:** Remove the `spoor` entry from `mcpServers` or `servers` in the files above.

---

## 9. Devin (Desktop, formerly Windsurf, and CLI)

1. **User scope** (`~/.config/devin/mcp_config.json`, or `%APPDATA%\devin\mcp_config.json` on Windows):
   ```json
   { "mcpServers": { "spoor": { "command": "/ABS/PATH/TO/spoor", "args": ["mcp"] } } }
   ```
   Windsurf itself, and the Cascade agent in Devin Desktop, read `~/.codeium/windsurf/mcp_config.json` instead, with the same content.
2. **Project scope** (`.devin/mcp_config.json`) uses the same `mcpServers.spoor` shape. Also copy `integrations/antigravity/rules/AGENTS.md` to `.devin/rules/spoor.md`, and put this before its text:
   ```yaml
   ---
   trigger: always_on
   ---
   ```

**Removal:** Remove `mcpServers.spoor` and delete `.devin/rules/spoor.md`.

---

## 10. Kiro

1. **User scope** (`~/.kiro/settings/mcp.json`):
   ```json
   { "mcpServers": { "spoor": { "command": "/ABS/PATH/TO/spoor", "args": ["mcp"] } } }
   ```
2. **Project scope** (`.kiro/settings/mcp.json`) uses the same shape. Also copy `integrations/antigravity/rules/AGENTS.md` to `.kiro/steering/spoor.md`.

**Removal:** Remove `mcpServers.spoor` and delete `.kiro/steering/spoor.md`.

---

## 11. Qwen Code

1. **MCP server** (`~/.qwen/settings.json` for user scope, `.qwen/settings.json` for project scope):
   ```json
   { "mcpServers": { "spoor": { "command": "/ABS/PATH/TO/spoor", "args": ["mcp"] } } }
   ```

**Removal:** Remove `mcpServers.spoor`.

---

## 12. Factory Droid

Use `~/.factory/` for user scope and `.factory/` for project scope.

1. **MCP server** (`mcp.json`):
   ```json
   { "mcpServers": { "spoor": { "command": "/ABS/PATH/TO/spoor", "args": ["mcp"] } } }
   ```
2. **Hooks** (`settings.local.json`):
   ```json
   {
     "hooks": {
       "PreToolUse": [
         {
           "matcher": "Execute",
           "hooks": [
             { "type": "command", "command": "'/ABS/PATH/TO/spoor' hook pre-tool --agent droid", "timeout": 5 }
           ],
           "commandRegex": "\\b(rg|grep|egrep|fgrep|ag|ack|find|fd|fdfind)\\b"
         }
       ],
       "SessionStart": [
         {
           "hooks": [
             { "type": "command", "command": "'/ABS/PATH/TO/spoor' hook session-start --agent droid", "timeout": 10 }
           ]
         }
       ]
     }
   }
   ```
   On Windows, put the path in double quotes (`\"C:\\...\\spoor.exe\"`), because Droid runs hooks with `cmd.exe`. Do not use `hooks.json` for this: an event there replaces the same event in your `settings.json`.
3. **Skill**: Copy `skills/spoor/` to `skills/spoor/` in that folder.
4. **Rule**: Add `integrations/antigravity/rules/AGENTS.md` inside `<!-- spoor:start -->` / `<!-- spoor:end -->` markers in `~/.factory/AGENTS.md`, or in the repository's `AGENTS.md`.

**Removal:** Remove `mcpServers.spoor`, the two hooks and the block in `AGENTS.md`, and delete `skills/spoor/`.

---

## Subagent CLI snippet (opt-in)

With `--subagent-snippet`, `spoor setup` also inserts a ≤ 250-byte block inside `<!-- spoor:subagent:start -->` / `<!-- spoor:subagent:end -->` markers in `CLAUDE.md` (Claude Code) or `AGENTS.md` (Codex, or project scope). It tells subagents without MCP access to use `spoor explore <sym>`, `spoor search <pattern>` and `spoor files <query>`. `spoor setup remove` removes only that block.

---

## Verify Any Setup

```sh
printf '%s\n' '{"jsonrpc":"2.0","id":1,"method":"tools/list"}' | spoor mcp
spoor doctor
```
