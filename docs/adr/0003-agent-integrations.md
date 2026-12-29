# 0003: Multi-agent integrations, expanded MCP server, and native hook engine

- **Status:** Accepted
- **Date:** 2026-12-23
- **Extends:** [0001-modular-layout.md](0001-modular-layout.md), [0002-binary-index-and-global-daemon.md](0002-binary-index-and-global-daemon.md)

## Context

`spoor` already exposed a single-tool MCP server (`search_code`), a portable `SKILL.md`, and a `.claude-plugin/plugin.json` manifest, leaving three gaps across modern agent ecosystems (Claude Code, Antigravity, Codex, OpenCode, Grok Build, and Hermes Agent):

1. **MCP parity:** Agents calling `search_code` lacked CLI options (`files_only`, `files_with_matches`, `max_per_file`, `max_files`, `max_line_chars`, `hidden`, `no_ignore`, `include_noise`, `scan`, `index`, `no_daemon`, `fresh`) as well as tools to inspect, build, or drop an **Index**, MCP tool `annotations` for safe read-only auto-approval, and `initialize.instructions`.
2. **Lifecycle and redirection:** Without hooks, agents kept calling built-in grep or shell `rg`/`grep` even in indexed or large (≥2,000-file) repositories, and cold daemons were not warmed at session start.
3. **Distribution and reversibility:** Installing `spoor` via `install.sh` delivers a single prebuilt binary with no repository checkout, so agent integrations had to work offline without npm/pip dependencies and revert cleanly during `spoor uninstall`.

## Decision

Keep the search, **Query**, and **Index** engines (`src/search/`, `src/query/`, `src/index/`) unchanged, keep `VERSION` at `0.1.2`, and add two Blood modules plus repo-side native plugin manifests.

### 1. Expanded MCP server (`src/mcp/`)

- `initialize` includes an `instructions` field guiding MCP hosts to prefer `search_code` with absolute paths on indexed or large repositories and to broaden filters before declaring absence.
- Expose four tools with MCP `annotations` (`readOnlyHint`, `destructiveHint`, `idempotentHint`, `openWorldHint`):
  - `search_code` (read-only): full parity with `spoor search` flags, retaining supervised `mcp-worker` execution, hybrid daemon **Nomination**/verification from ADR-0002, and **Budget** shaping.
  - `index_repo` (read-write, idempotent, minimum 60 s timeout): builds or updates `<repo>/.spoor/` and notifies the daemon.
  - `index_status` (read-only): inspects **Index** state, pending changes, and daemon attachment.
  - `drop_index` (destructive, idempotent): detaches from the daemon and deletes `<repo>/.spoor/`.

### 2. Native hook engine (`src/hook/`)

- **`spoor hook pre-tool [--agent auto|claude|antigravity|codex|grok|opencode|hermes]`**
  - Redirects compatible built-in grep calls (`Grep`, `grep_search`, `grep`, `search_files` excluding Hermes filename-glob `target: "files"`) and standalone shell search commands (`rg`, `grep`, `egrep`, `fgrep`, `git grep`, `ag`, `ack`, including optional leading `cd <dir> &&`).
  - Only intercepts directory searches when an **Index** exists (via `find_index_root`) or the directory reaches 2,000 examinable files (via bounded `reaches_file_threshold` in `src/files/files.blood`).
  - Passes through (allows) on small unindexed repos, single-file searches, pipelines, redirections, command substitutions, unsupported flags (`-g`, `-t`, `-A`/`-B`/`-C`, `-U`, `-P`, `-v`, `-o`, etc.), non-recursive `grep`, PCRE constructs, patterns refused by `spoor.query.compile`, or malformed JSON (fail-open).
  - Deduplication guard: when running as `claude` inside Grok (`GROK_HOOK_EVENT` set) and `${GROK_HOME:-$HOME/.grok}/hooks/spoor.json` exists, emits an empty allow to prevent double firing.
- **`spoor hook session-start [--agent ...]`**
  - Never mutates the repository or creates `.spoor/`.
  - When an **Index** exists, ensures the daemon is running and emits a brief context note.
  - When unindexed and ≥2,000 examinable files exist, emits a hint suggesting `spoor index` / `index_repo`.

### 3. Offline embedded integration manager (`src/integrate/`)

- **Embedded templates (`src/integrate/templates.blood`):** Stores `skills/spoor/SKILL.md`, `references/setup.md`, the Antigravity plugin manifest and rule, the zero-dependency OpenCode ESM plugin, and the zero-dependency Hermes Python plugin as verbatim raw string literals kept byte-for-byte in sync with repo files (verified by `tests/test_integrations.py`). `agents.blood` substitutes the resolved absolute `spoor` binary path when materializing configs and plugins so desktop hosts without shell `PATH` locate the binary reliably.
- **Non-destructive format editors (`src/integrate/formats.blood`):** JSON/JSONC comment-stripping parser + lossless `std.json.Value` merging, TOML `[mcp_servers.spoor]` section upsert/remove, YAML `mcp_servers.spoor` / `plugins.enabled` upsert/remove, and Markdown managed blocks (`<!-- spoor:start -->` ... `<!-- spoor:end -->`).
- **State manifest (`src/integrate/state.blood`):** Records created files, directories, and modified config entries under `${SPOOR_STATE_DIR:-${XDG_STATE_HOME:-$HOME/.local/state}/spoor}/integrations.json` so `spoor setup --remove` and `spoor uninstall` undo only spoor-managed state.
- **Surface specifics:**
  - **Claude Code:** `~/.claude.json` (`.mcp.json`), `~/.claude/settings.json` (`.claude/settings.json`), `~/.claude/skills/spoor/`, `~/.claude/rules/spoor.md`.
  - **Antigravity:** Self-contained native plugin at `~/.gemini/config/plugins/spoor/` (`.agents/plugins/spoor/` in project scope) with `hooks.json` at the plugin root.
  - **Codex:** `[mcp_servers.spoor]` in `config.toml`, `hooks.json`, skill, and managed `AGENTS.md` block.
  - **OpenCode:** Auto-detects V2 (`mcp.servers` with `codemode: false` + `plugins`) vs V1 (`mcp.<name>` + `plugin`), defaulting to V2 on new files, and handles `opencode.jsonc`.
  - **Grok Build:** TUI (`~/.grok/`) plus Desktop App (`~/.cursor/` when present, including project `.cursor/` MCP + `.mdc` rule when present).
  - **Hermes Agent:** Zero-dep Python plugin in `$HERMES_HOME/plugins/spoor/` (works across CLI, TUI, and gateway where shell hooks are skipped), `mcp_servers.spoor` and `plugins.enabled` in `config.yaml`, skill, and project-scope `AGENTS.md` block.

### 4. Lifecycle (`install.sh` and `spoor uninstall`)

- `install.sh` runs `"$DEST" setup` automatically after verifying the installed binary (`--no-setup` / `SPOOR_NO_SETUP=1` opts out). It preserves the single-binary archive security model.
- `spoor uninstall` previews and removes recorded integrations by default before removing the binary (`--keep-integrations` opts out), aborting before binary removal if integration cleanup fails. `src/uninstall/uninstall.blood` stays pure of `Env`/`Stdio`.

### 5. Repo-side native manifests

- Root multi-standard manifests (`.claude-plugin/plugin.json`, `.claude-plugin/marketplace.json`, `.mcp.json`, `hooks/hooks.json`, `plugin.json` + `mcp.json` for Agent Plugins 1.0, `.codex-plugin/plugin.json`, `hooks/codex-hooks.json`, `.agents/plugins/marketplace.json`, `.cursor-plugin/plugin.json`, `.cursor-plugin/marketplace.json`).
- Runtime-specific bundles under `integrations/antigravity/`, `integrations/opencode/`, and `integrations/hermes/`.

### 6. Updated module DAG

Extending ADR-0001 and ADR-0002 while keeping dependencies strictly acyclic:

- `main` -> `cli`, `mcp`, `daemon`, `integrate`, `hook`
- `cli` -> `budget`, `search`, `query`, `index`, `files`, `uninstall`, `daemon`, `integrate`
- `mcp` -> `budget`, `search`, `query`, `index`, `daemon`
- `hook` -> `budget`, `query`, `index`, `files`, `daemon`
- `integrate` -> `budget`, `index`, `daemon`
- `daemon` -> `search`, `query`, `index`, `files`
- `budget` -> `search`
- `search` -> `query`, `index`, `files`
- `index` -> `files`
- `uninstall` -> (stdlib only)

## Consequences

- `spoor` stays a single self-contained, offline binary with zero npm/pip runtime dependencies.
- All six target agents share one consistent hook policy, one MCP contract, and one skill specification.
- Every automated edit is idempotent, tracked in `integrations.json`, audited by `spoor doctor`, and cleanly reversible via `spoor setup --remove` or `spoor uninstall`.
- Existing repos smaller than 2,000 files without an **Index** continue using native tools transparently with zero disruption.
