# Set up spoor

## Install the binary (and auto-configure agents)

Works on macOS (arm64), Linux (x86-64 or arm64), and Windows (x64). The installers download the latest release, verify its SHA-256 checksum, inspect the archive before extraction, install `spoor`, automatically run `spoor setup` for any detected agents (Claude Code, Antigravity, Codex, OpenCode, Grok Build, Hermes Agent, Factory Droid, Gemini CLI, GitHub Copilot, Devin (formerly Windsurf), Kiro, Qwen Code), and start the background daemon (`spoor daemon start`):

```sh
# macOS / Linux
curl --proto '=https' --tlsv1.2 -fsSL https://raw.githubusercontent.com/Zozi96/spoor/main/install.sh | sh
spoor --version
spoor doctor
```

```powershell
# Windows (PowerShell 5.1+ / pwsh)
irm https://raw.githubusercontent.com/Zozi96/spoor/main/install.ps1 | iex
spoor --version
spoor doctor
```

Pass `sh -s -- --no-setup` / `--no-daemon` (or `-NoSetup` / `-NoDaemon` / `-NoPath` in PowerShell, or `SPOOR_NO_SETUP=1` / `SPOOR_NO_DAEMON=1` / `SPOOR_NO_PATH=1`) to skip agent auto-setup, daemon startup, or User `PATH` edits. Pass `--version X.Y.Z --dir DIR` (or `-Version X.Y.Z -Dir DIR`) to pick a specific version and directory.

Windows x64 is built on Blood `0.0.26`'s experimental Windows target (symlink creation requires Developer Mode / elevation, and POSIX `chmod` / newline-in-filename checks do not apply to NTFS). Blood `0.0.26` publishes only `linux-x86_64`, `linux-arm64`, `macos-arm64` and `windows-x86_64`, so `macos-x86_64` and `windows-arm64` have no artifact yet. Update explicitly with `spoor upgrade --check` / `spoor upgrade` (SHA-256 verified, no background checks).

If no release is published yet, build from source. That needs Clang 16+ and [Blood](https://github.com/anomalyco/blood) **0.0.26 exactly**: Blood is pre-alpha and another version may not build spoor. If `blood --version` reports another version, tell the user instead of changing it.

```sh
git clone https://github.com/Zozi96/spoor && cd spoor
./build.sh                                   # produces ./spoor
ln -s "$PWD/spoor" ~/.local/bin/         # or any folder on PATH
spoor setup
```

## Manage agent integrations

```sh
spoor setup                                 # auto-detect and configure installed agents (user scope)
spoor setup --agent claude,codex --dry-run  # preview changes for specific agents
spoor setup --scope project -d /path/to/repo
spoor setup --agent claude --allow-tools    # Claude Code: also allow the 5 read-only tools
spoor setup --agent claude,codex --prompt-context  # opt-in experimental UserPromptSubmit context hook
spoor setup --agent claude --subagent-snippet  # opt-in ≤250-byte CLI snippet for subagents without MCP
spoor doctor                                # verify binary, daemon, index, and agent configs
spoor setup remove                          # cleanly remove spoor-managed entries
```

Hooks activate in any indexed repository or unindexed repository with 500+ searchable files. They redirect `Grep`/`Glob` and shell `rg`/`grep`/`git grep`/`find`/`fd`/`fdfind` when spoor finds what the call would find, add fan-out and **Dangling Reference** notes on edits and deletions that neither block nor approve them, and never auto-index silently on `SessionStart`.

`--prompt-context` is **off by default** and currently experimental (Claude Code and Codex CLI only): it adds a `UserPromptSubmit` hook that injects a brief verified-live `graph(mode="explore")` excerpt for structural code prompts while staying silent and non-blocking on trivial prompts, unindexed repositories, a stopped daemon, or malformed input. Re-run `spoor setup` without the flag (or run `spoor setup remove`) to remove it. Do not treat it as recommended until the paid paired A/B confirms a net benefit.

`--subagent-snippet` is **off by default** too: it writes a ≤250-byte block (`spoor explore <sym>`, `spoor search`, `spoor files`) between `<!-- spoor:subagent:start -->` and `<!-- spoor:subagent:end -->` in `CLAUDE.md` (Claude Code) or `AGENTS.md` (Codex, or project scope). Existing content and the `<!-- spoor:start -->` rule block stay untouched; re-run without the flag or use `spoor setup remove` to drop it cleanly.

Setup prints the steps that only the user can take. Pass them on, and do not take them yourself:

- **Claude Code** asks before each spoor call until a rule allows it, and until then the hook leaves searches with `Grep`. `--allow-tools` adds that rule for `search_code`, `find_files`, `read_code`, `graph` and `workspace_changes`. In a terminal, a plain `spoor setup` asks the person; run by you, it does not, so ask the user first: `Read(...)` deny rules do not apply to MCP tools, so spoor could then read a file that such a rule protects. With `--scope project`, Claude Code applies project `permissions.allow` only after you trust the workspace (for headless `claude -p`, pass `--allowedTools` or use user scope).
- **Codex** skips new hooks until the user approves them in `/hooks`.
- **Factory Droid** may ask before each spoor call, and its hook leaves shell searches alone unless the session runs at High autonomy.
- **Hermes Agent** loads plugins from a project only with `HERMES_ENABLE_PROJECT_PLUGINS=1`.

If the user installed the spoor plugin in Claude Code or Codex, it brings everything already, and `spoor setup` skips that agent.

For agent-delegated setup prompts, the full capability matrix, and manual step-by-step instructions for all 12 agents, see `docs/integrations/README.md`, `docs/integrations/agent-setup.md`, and `docs/integrations/manual-setup.md`.

## Connect the MCP server

`spoor mcp` is a stdio server exposing **7 polymorphic MCP tools** with annotations: `search_code` (full CLI parity; compact `spoor.search/v2` JSON default, `schema: "v1"` opt-in), `find_files` (zero-walk file finder over daemon RAM), `read_code` (**Surgical Read** with content hashes and shared **Session** memory), `graph` (`mode`: `explore`, `def`, `refs`, `callers`, `callees`, `impact`, `call_path`, `file_deps`, `dead_code`, `arch_map` with explicit **Edge Confidence**), `workspace_changes` (`mode`: `files`, `symbols`, `dangling`), `edit_code` (`op`: `rename_symbol`, `batch_replace`, `edit_symbol`, `insert_after_symbol` with tiered safety and rollback), and `index_manage` (`action`: `status`, `build`, `watch`, `unwatch`, `drop`). Most hosts take this shape:

```json
{ "mcpServers": { "spoor": { "command": "/absolute/path/to/spoor", "args": ["mcp"] } } }
```

Use the absolute path of the binary: hosts started from a desktop often do not see the shell's `PATH`. Most hosts load new servers only after a restart.

The server stops a search after 10 seconds (`edit_code` and `index_manage` get at least 60 seconds) and returns an error without results. Index the repo first; if it is so large that searches still time out, use `"args": ["mcp", "--timeout", "30"]`. The CLI has no time limit.

## Check that it works

```sh
printf '%s\n' '{"jsonrpc":"2.0","id":1,"method":"tools/list"}' | spoor mcp
```

The reply is one line of JSON listing the 7 tools: `search_code`, `find_files`, `read_code`, `graph`, `workspace_changes`, `edit_code`, and `index_manage`.

## Uninstall

```sh
spoor uninstall --dry-run              # preview binary, symlinks, and integration cleanup
spoor uninstall                        # confirm and remove binary + recorded integrations
spoor uninstall --keep-integrations    # remove only the binary and symlinks
```

`spoor uninstall` removes the running binary, verified symlinks or hardlinks found via `argv[0]`, `PATH`, or `~/.local/bin`, and (unless `--keep-integrations` is passed) only the agent integration entries recorded by `spoor setup`. Repository Indexes (in `<repo>/.spoor/` or the user cache when `SPOOR_CACHE_DIR` is set or an existing cache index is kept) are left untouched (`spoor index drop <repo>` removes one).
