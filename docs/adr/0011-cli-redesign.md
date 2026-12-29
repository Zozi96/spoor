# 0011: Dual-mode hybrid CLI redesign and declarative parser

- **Status:** Implemented (Phases 1–4 complete; [#52](https://github.com/Zozi96/spoor/issues/52), [#53](https://github.com/Zozi96/spoor/issues/53), [#54](https://github.com/Zozi96/spoor/issues/54), [#55](https://github.com/Zozi96/spoor/issues/55))
- **Date:** 2026-12-28
- **Extends:** [0001-modular-layout.md](0001-modular-layout.md), [0005-agent-output-contract-and-ranking.md](0005-agent-output-contract-and-ranking.md), [0006-v03-architecture-and-roadmap.md](0006-v03-architecture-and-roadmap.md)
- **Tracking:** [#51](https://github.com/Zozi96/spoor/issues/51) (Phases 1–4: [#52](https://github.com/Zozi96/spoor/issues/52), [#53](https://github.com/Zozi96/spoor/issues/53), [#54](https://github.com/Zozi96/spoor/issues/54), [#55](https://github.com/Zozi96/spoor/issues/55))

> **Reopened / preserved prior decisions**
>
> - _Reopens [ADR-0006](0006-v03-architecture-and-roadmap.md) §7 (granular flat CLI):_ replaces the flat list of 25+ top-level commands with a hybrid hierarchy that keeps everyday discovery commands at the root and groups structural **Code Graph**, **Structured Edit**, **Index**, and daemon families under dedicated parent commands. The **7 polymorphic MCP tools** remain unchanged.
> - _Reopens [ADR-0005](0005-agent-output-contract-and-ranking.md) §1 and §3 (CLI defaults):_ switches CLI `search --json` to compact `spoor.search/v2` by default (`--schema v1` opt-in) and switches budgeted plain-text `search` to `--order ranked` by default (keeping `-l` / `--files-with-matches` fast-streaming and `--order walk` opt-in).
> - _Preserves [ADR-0006](0006-v03-architecture-and-roadmap.md) §6_ (tiered **Structured Edit** safety), _[ADR-0007](0007-hooks-that-do-not-decide.md) §1_ (hooks inform only, never decide), and _[ADR-0008](0008-safety-net-roadmap.md) §6_ (single pure-Blood binary, zero external dependencies, zero telemetry).

## Context

`spoor`'s MCP surface was consolidated into 7 coherent polymorphic tools in `v0.3`, while its CLI grew organically across `v0.1`–`v0.5` into 25+ flat top-level commands parsed by independent hand-written loops (`src/main.blood`, `src/cli/*.blood`, `src/integrate/agents.blood`, `src/upgrade/upgrade.blood`, `src/hook/hook.blood`). An audit of `v0.5.1` exposes five structural problems that hurt both humans in interactive terminals and coding agents running shell commands (for example subagents without MCP):

1. **Flat command sprawl and poor discoverability:**
   - 25+ top-level verbs (`search`, `files`, `read`, `def`, `refs`, `callers`, `callees`, `explore`, `impact`, `path`, `deps`, `dead`, `arch`, `changes`, `rename`, `replace`, `edit`, `index`, `status`, `drop`, `daemon`, `setup`, `doctor`, `hook`, `uninstall`, `upgrade`, `mcp`); only `daemon` nests subcommands.
   - Almost no subcommand accepts `--help` or `-h` (`spoor search --help` fails with `unknown option --help` and exit `2`; `spoor setup --help` exits `2`). `spoor --help` writes 52 ungrouped lines to `stderr` and documents options for only 7 commands. There is no `spoor help <command>`, no typo suggestion, and no shell completion.
2. **Rigid, inconsistent argument parsing:**
   - Every parser rejects `--flag=value` (explicitly warned against in `skills/spoor/SKILL.md`: "`--budget=4000` is refused") and rejects short-flag bundling (`-iF`, `-iw`, `-C2`).
   - End-of-options `--` is implemented in some commands (`search`, `files`, `read`, `def`, `refs`, `explore`, `changes`, `rename`, `replace`, `edit`) and missing in others (`impact`, `path`, `deps`, `dead`, `arch`, `index`, `status`, `drop`, `setup`, `doctor`, `upgrade`).
   - Global options cannot precede a subcommand (`spoor --json search foo` fails with `unknown command --json`).
   - `search` has no `-e` / `--pattern` option for dash-prefixed patterns.
3. **Fragile positional heuristics and flag inconsistencies:**
   - `spoor files [query] [path]` and `spoor deps [file] [path]` guess whether a single positional argument is a directory via `looks_like_dir_arg`, which treats a bare directory name like `spoor files src` as a filename query unless prefixed with `./` or suffixed with `/`.
   - `spoor search --expr '...' <path>` repurposes positional slot 0 as `<path>`.
   - `spoor setup` and `spoor doctor` use `--dir PATH` while every other command uses positional `[path]`.
   - `spoor changes --since MS` requires raw Unix epoch milliseconds (`u64`), whereas `spoor search --modified-since` accepts human durations and ISO dates (`90m`, `2h`, `3d`, `2026-12-24`).
   - `spoor def --outline <file>` duplicates `spoor read <file> --outline`; `spoor read` requires `--symbol NAME` while `spoor edit` accepts positional `<symbol>`; `spoor search` exposes both `--files-only` and `-l`; `rename`/`replace` carry a redundant `--confirm` alias for `--apply`.
4. **CLI ↔ MCP default drift:**
   - `spoor explore`, `spoor def`, `spoor callers`, and `spoor callees` default to query-time lexical search even when a **Code Graph** (`graph.bgi`) exists. Getting MCP-equivalent output from the CLI requires `spoor explore --graph --verbatim <name>` (and CLI `explore` lacks `--session` / `--seen`).
   - `spoor search --json` defaults to `spoor.search/v1` on the CLI while MCP defaults to compact `spoor.search/v2`.
   - Plain-text `spoor search` defaults to `--order walk`, so a 2,000-token **Budget** often fills with alphabetically early call sites instead of **Definitions**.
   - Operational commands (`status`, `index`, `daemon status`, `doctor`) emit text only (with raw epoch milliseconds and raw byte counts in `status`) and lack versioned `--json` output.
5. **Exit-code and presentation rough edges:**
   - `spoor changes --mode dangling` exits `0` when **Dangling References** are found and `1` when clean (grep-style), which is inverted for CI/pre-commit safety checks.
   - No ANSI color highlighting or `NO_COLOR` support in interactive TTYs.

## Design Principles

1. **Dual-adaptive presentation, invariant semantics:**
   - When `stdout` is an interactive TTY (and color is not disabled), `spoor` renders ANSI styling and human-readable units (`12.4 MB`, `3m ago`) in summary views.
   - Piping output or running inside a coding agent disables ANSI styling and interactive prompts, **without changing semantics**: ranking order, **Budget**, matched lines, JSON schemas, and exit codes never change merely because `stdout` is not a TTY.
2. **CLI ↔ MCP convergence:**
   - The CLI uses the same modern defaults as MCP — **Code Graph** automatically when present, verbatim `explore` by default, compact `spoor.search/v2` for `--json` — with explicit opt-out flags (`--no-graph`/`--scan`, `--compact`, `--schema v1`).
3. **Zero magic positional guessing:**
   - Every positional slot has one unambiguous meaning. Repository/directory scoping is always available via the global `-d`/`--dir <path>` flag; positional `[path]` is allowed only where its slot cannot collide with a query or file target.
4. **Single declarative source of truth:**
   - One pure-Blood command/flag registry in `src/cli/` drives argument parsing, `--help`, validation, typo suggestions, and shell completions so documentation and parser behavior cannot drift.

## Decision

### §1. Hybrid Command Hierarchy

Keep high-frequency discovery and inspection commands at the root, group structural graph, editing, and lifecycle families under parent commands, and separate agent plumbing in `--help`:

```text
spoor
├── Everyday discovery & reading (root)
│   ├── search <pattern> [path]              # indexed regex/literal/boolean search
│   ├── files [query]                        # zero-walk filename/path finder (repo via -d/--dir)
│   ├── read <file[#Lline|:s-e]> [<symbol>]  # Surgical Read (lines, anchor, symbol, outline)
│   ├── explore <query> [path]               # one-shot verbatim Code Graph overview
│   ├── def <name> [path]                    # find Definitions (auto Code Graph)
│   ├── refs <name> [path]                   # classified References grouped by scope
│   └── changes [files|symbols|dangling] [path]  # live daemon Journal & Dangling References
│
├── Code Graph (spoor graph)
│   ├── graph callers <name> [path]          # callers (auto Code Graph, lexical fallback)
│   ├── graph callees <name> [path]          # callees (auto Code Graph, lexical fallback)
│   ├── graph impact <target|--changed> [path]   # bounded N-hop blast radius
│   ├── graph path <from> <to> [path]        # shortest call path (BFS)
│   ├── graph deps [all|importers|dependencies|cycles] [file]  # imports & Tarjan SCC cycles
│   ├── graph dead [path]                    # unreferenced Definitions (with caveats)
│   └── graph arch [path]                    # Architecture Map (hubs + communities)
│
├── Structured Edits (spoor edit)
│   ├── edit symbol <file> <symbol>          # replace one Definition body (--expected-hash)
│   ├── edit insert <file> <symbol>          # insert code after a Definition (--expected-hash)
│   ├── edit rename <old> <new> [path]       # multi-file symbol rename (Edit Plan -> --apply)
│   └── edit replace <pattern> <repl> [path] # scoped multi-file replace (Edit Plan -> --apply)
│
├── Workspace, Index & Daemon
│   ├── status [path]                        # unified overview: Index + Code Graph + daemon + changes
│   ├── index [build] [path]                 # build or incrementally update Index & Code Graph
│   ├── index status [path]                  # detailed Index & Code Graph inspection
│   ├── index drop [path]                    # detach from daemon and delete Index
│   └── daemon <start|stop|status>           # global per-user daemon control
│
├── Setup & Maintenance
│   ├── setup [install]                      # detect and configure coding agents
│   ├── setup remove                         # cleanly revert spoor-managed agent configs
│   ├── doctor                               # verify binary, daemon, Index, and agent configs
│   ├── upgrade                              # verified self-upgrade
│   ├── uninstall                            # remove binary and recorded agent integrations
│   └── completions <bash|zsh|fish|powershell>   # shell completion script generator
│
├── Plumbing (separate section at bottom of --help)
│   ├── mcp [--timeout SECONDS]              # 7-tool MCP server on stdio
│   └── hook <pre-tool|session-start|prompt-context> [--agent NAME]
│
├── Hidden internal (omitted from --help and completions)
│   ├── daemon-run
│   └── mcp-worker
│
└── Meta
    ├── help [command [subcommand]]
    └── version | --version | -V
```

#### Shorthand subcommand disambiguation

Default subcommands keep the common invocation short without reintroducing fragile heuristics:

- **`spoor index`**: if the first non-option token is `build`, `status`, or `drop`, dispatch to that subcommand; otherwise treat it as `spoor index build [path]`. To index a directory literally named `status`, pass `spoor index build ./status` or `spoor index -d status`.
- **`spoor changes`**: if the first non-option token is `files`, `symbols`, or `dangling`, dispatch to that subcommand; otherwise treat it as `spoor changes files [path]`.
- **`spoor graph deps`**: if the first non-option token is `all`, `importers`, `dependencies`, or `cycles`, dispatch to that submode (`cycles` takes no `<file>` argument; scope the repository with `-d`/`--dir`). Otherwise dispatch to `all` with `<file>`.
- **`spoor setup`**: if the first non-option token is `install` or `remove`, dispatch to that subcommand; otherwise treat it as `spoor setup install`.

### §2. Global Flags, Target Resolution, and Flag Cleanup

#### Global flags

Accepted **before or after** any command or subcommand (parsed once by the shared parser):

| Flag | Meaning | Notes |
|---|---|---|
| `-d, --dir <path>` | Target repository or working directory | Replaces `setup`/`doctor` `--dir` and resolves all ambiguous path slots. Passing both `-d` and a positional `[path]` is a usage error (exit `2`). Leaves **`-C N` strictly reserved for `--context N`** (ripgrep/grep parity). |
| `--json` | Emit versioned JSON to `stdout` | Supported on all query, edit, and operational (`status`, `index`, `daemon status`, `doctor`) commands. |
| `--color <auto\|always\|never>` | Control ANSI color styling | Default `auto` (TTY only). Honors `NO_COLOR` and `CLICOLOR_FORCE` (§3). |
| `-q, --quiet` | Suppress non-fatal advisory, progress, and deprecation notes on `stderr` | Never suppresses primary `stdout` output or fatal errors. |
| `--no-daemon` | Bypass the global daemon and read `mmap` segments or disk directly | Accepted on all daemon-backed commands; ignored or rejected cleanly on non-daemon commands (`completions`, `upgrade`). |
| `-h, --help` | Print command-specific help to `stdout` and exit `0` | Works at root and on every command/subcommand. |
| `-V, --version` | Print `spoor <version>` to `stdout` and exit `0` | Top-level (alongside `spoor version`). |

#### Per-command contract and flag cleanups

| Command | Positional args | Key flags & defaults | Concrete changes from `v0.5.1` |
|---|---|---|---|
| `search` | `<pattern> [path]` (omit `<pattern>` when `-e` or `--expr` is used) | `-i`, `-F`, `-w`, `-U`, `-e/--pattern`, `-g`, `-t`, `-T`, `-A`, `-B`, `-C`, `-l/--files-with-matches`, `-c/--count`, `--and`, `--not`, `--near`, `--expr`, `--also`, `--budget` (silent alias `--max-tokens`), `--max-per-file`, `--max-files`, `--max-line-chars`, `--hidden`, `--no-ignore`, `--include-noise`, `--schema v2\|v1`, `--order ranked\|walk\|recent`, `--cursor`, `--overview`/`--no-overview`, `--modified-since`, `--changed-this-session`, `--session`, `--seen`, `--scan`, `--index`, `--fresh`, `--timeout`, `--stats` | Default `--order` becomes **`ranked`** everywhere except `-l` (which streams fast without ranking). Default `--json` schema becomes **`v2`** (`--schema v1` opt-in). Adds `-e`/`--pattern` for dash-prefixed patterns (passing `-e` multiple times exits `2` pointing to `a\|b` or `--also` to avoid silent semantic mismatch with `rg -e`). Renames `--files-only` to **`-c`/`--count`** (`--files-only` deprecated alias). `--expr` no longer shifts positional 0 to `<path>` (use `-d`/`--dir`). |
| `files` | `[query]` | `-g`, `-t`, `-T`, `--hidden`, `--no-ignore`, `--include-noise`, `--scan`, `--budget`, `--max-files` | Removes `looks_like_dir_arg` heuristic; directory scoping uses `-d`/`--dir`. |
| `read` | `<file[#Lline\|:start-end]> [<symbol>]` | `--symbol`, `--enclosing`, `--outline`, `-C/--context`, `--budget`, `--max-line-chars`, `--session`, `--seen` | Accepts optional positional `<symbol>` (matching `edit symbol`; conflicts with `--symbol` -> exit `2`). Canonical owner of `--outline`. |
| `explore` | `<query> [path]` | `--compact`, `--no-graph`, `--scan`, `--index`, `--fresh`, `--budget` (default `3000` verbatim, `1000` with `--compact`), `--max-files`, `--max-line-chars`, `--hidden`, `--no-ignore`, `--include-noise`, `--session`, `--seen`, `--stats` | **Auto-uses Code Graph + verbatim source by default** (matching MCP `graph(mode="explore")`). Adds `--session` and `--seen` for CLI subagent **In Context** deduplication. `--no-graph` or `--scan` forces query-time lexical exploration. |
| `def` | `<name> [path]` | `--no-graph`, `--scan`, `--index`, `--fresh`, `--budget`, `--max-per-file`, `--max-files`, `--max-line-chars`, `--cursor`, `--overview`/`--no-overview`, `--hidden`, `--no-ignore`, `--include-noise` | **Auto-uses Code Graph** when present (transparently falls back to **Index**/**Scan** if absent or when `--no-graph`/`--scan`/`--no-ignore`/`--include-noise` is passed). `--outline` deprecated in favor of `spoor read <file> --outline`. |
| `refs` | `<name> [path]` | `--scan`, `--index`, `--fresh`, `--budget`, `--max-per-file`, `--max-files`, `--max-line-chars`, `--hidden`, `--no-ignore`, `--include-noise`, `--stats` | Unchanged semantics; gains global flags, `--help`, `--flag=value`. |
| `changes` | `[files\|symbols\|dangling] [path]` | `--since TIME\|MS`, `--deleted REL` (repeatable), `--removed-def NAME` (repeatable), `--budget` | `--mode` replaced by subcommands (`files` default). `--since` unified via `spoor.search.parse_since` to accept human durations (`90m`, `2h`, `3d`, `1w`), ISO-8601 UTC timestamps, **and** raw epoch ms (`u64`). Canonical `changes dangling` uses linter exit codes (§4). |
| `graph callers\|callees` | `<name> [path]` | `--no-graph`, `--scan`, `--index`, `--fresh`, `--budget`, `--max-per-file`, `--max-files`, `--max-line-chars`, `--hidden`, `--no-ignore`, `--include-noise`, `--stats` | Moved under `spoor graph`; **auto-uses Code Graph** when present with lexical fallback. |
| `graph impact` | `<target> [path]` (or `--changed [path]`) | `--changed`, `--hops N` (default `3`), `--budget` | Moved under `spoor graph`. |
| `graph path` | `<from> <to> [path]` | `--max-depth N` (default `8`), `--budget` | Moved under `spoor graph`. |
| `graph deps` | `[all\|importers\|dependencies\|cycles] [file]` | `--budget` | Moved under `spoor graph`; `--mode` replaced by subcommands; removes `looks_like_dir_arg` (repo scoping via `-d`/`--dir`). |
| `graph dead` | `[path]` | `--scope PREFIX`, `--budget` | Moved under `spoor graph`. |
| `graph arch` | `[path]` | `--top N` (default `10`), `--budget` | Moved under `spoor graph`. |
| `edit symbol\|insert` | `<file> <symbol>` | `--expected-hash H` (required to apply), `--body CODE` \| `--body-file FILE` (or `stdin`), `--dry-run` | `edit insert` replaces `--insert-after`. Preserves ADR-0006 §6 single-file safety (applies when `--expected-hash` matches unless `--dry-run`). |
| `edit rename` | `<old> <new> [path]` | `--apply`, `--dry-run`, `--include-strings`, `--include-comments`, `-g`, `-t`, `-T`, `--expected-hash H` | Moved under `spoor edit`. Preview **Edit Plan** by default; `--apply` writes with atomic rollback. Redundant `--confirm` removed. |
| `edit replace` | `<pattern> <replacement> [path]` | `-F`, `--apply`, `--dry-run`, `-g`, `-t`, `-T`, `--expected-hash H` | Moved under `spoor edit`. Preview **Edit Plan** by default; `--apply` writes with atomic rollback. Redundant `--confirm` removed. |
| `status` | `[path]` | `--json` | **Upgraded to unified workspace overview:** **Index** health + **Code Graph** stats + daemon state + pending/**Journal** summary. Human-readable units in TTY. |
| `index [build\|status\|drop]` | `[path]` | `build`: `--rebuild`, `--local`; `drop`: `--dry-run`; all: `--json` | Consolidates `index` + `drop` + dedicated index inspection under `index`; bare `spoor index [path]` builds/updates. |
| `daemon <start\|stop\|status>` | — | `start`: `--cache-mb N`; `status`: `--json` | Adds `--json` (`spoor.daemon/v1`) to `daemon status`. |
| `setup [install\|remove]` | `[path]` (when `--scope project`) | `--agent LIST\|all`, `--scope user\|project`, `--allow-tools`, `--prompt-context`, `--subagent-snippet`, `--dry-run` | `setup remove` replaces `--remove`. Uses global `-d`/`--dir` (or `[path]` in project scope). |
| `doctor` | `[path]` (when `--scope project`) | `--agent LIST\|all`, `--scope user\|project`, `--json` | Adds `--json` (`spoor.doctor/v1`) and global `-d`/`--dir`. |
| `upgrade` | — | `--check`, `--version X.Y.Z`, `--repo OWNER/REPO`, `--archive FILE`, `--checksums FILE`, `--force`, `--dry-run`, `-y/--yes` | Adds `-y` short flag matching `uninstall`. |
| `uninstall` | — | `--keep-integrations`, `--dry-run`, `-y/--yes` | Unchanged behavior; inherits shared parser and `--help`. |
| `completions` | `<bash\|zsh\|fish\|powershell>` | — | Generates static completion script to `stdout` from `CommandSpec`. |

### §3. Dual-Mode Presentation and JSON Contracts

#### TTY vs non-TTY rules

| Dimension | Interactive TTY (`isatty(1)`) | Non-TTY (pipe, subagent, CI) |
|---|---|---|
| **ANSI color** (`--color auto`) | Enabled unless `NO_COLOR` is set (non-empty); `CLICOLOR_FORCE=1` or `--color always` forces on | Disabled unless `--color always` or `CLICOLOR_FORCE=1` |
| **Human units** (`status`, `index`, `daemon`) | Formatted (`12.4 MB`, `3m ago`, `621 ms`) | Formatted in plain text; raw integers (`bytes`, `updated_ms`, `age_s`) in `--json` |
| **Interactive prompts** (`uninstall`, `upgrade`) | Prompt `[y/N]` on `stderr` when both `stdin` and `stderr` are TTYs | Refuse cleanly unless `-y`/`--yes` or `--dry-run` |
| **Ranking, matching, Budget, schemas, exit codes** | **Identical** | **Identical** |

#### Stream discipline

- **`stdout`**: primary command output (matches, file lists, code slices, graph answers, diffs, JSON documents, completion scripts), plus `--help` / `-h` / `help` and `--version` / `-V` / `version`.
- **`stderr`**: usage errors (exit `2`), operational errors (exit `1`), bare `spoor` summary help, declared degradation notices (`scanning (...)`), zero-result **Diagnostics** / **Near Miss** notes in plain text, `--stats`, deprecation warnings, and interactive confirmation prompts.

#### JSON schemas

Every JSON response carries `"schema": "spoor.<domain>/v<N>"` as its first key:

- **Existing schemas preserved:** `spoor.search/v2` (now CLI default), `spoor.search/v1` (opt-in via `--schema v1`), `spoor.files/v1`, `spoor.read/v1`, `spoor.symbols/v1`, `spoor.refs/v1`, `spoor.explore/v1`, `spoor.graph/v1`, `spoor.changes/v1`, `spoor.edit/v1`.
- **New operational schemas (`v1`):**
  - `spoor.status/v1` (`spoor status --json`): `{ schema, root, index: { present, path, format, files, binary, stale, bytes, created_ms, updated_ms, generation, pending: { added, changed, gone, unchanged } }, graph: { present, definitions, edges, bytes }, daemon: { running, attached, overlay_files, dirty, cache_used_bytes, cache_max_bytes }, changes: { tracked, files_changed } }`.
  - `spoor.index/v1` (`spoor index [build|status|drop] --json`): `{ schema, action, root, path, ok, rebuilt?, compacted?, files?, trigrams?, postings?, bytes?, added?, changed?, gone?, unchanged?, elapsed_ms?, dropped? }`.
  - `spoor.daemon/v1` (`spoor daemon status --json`): `{ schema, running, pid?, version?, uptime_s?, cache_used_bytes?, cache_max_bytes?, repos: [{ root, files, overlay_files, dirty, idle_s }] }`.
  - `spoor.doctor/v1` (`spoor doctor --json`): `{ schema, ok, binary: { path, version }, daemon: { running, pid? }, agents: [{ name, scope, status, details, issues }] }`.

### §4. Exit Code Matrix

`2` **always** indicates a usage error (unknown command/flag, missing value, conflicting flags such as `-d` + positional `[path]` or `--scan` + `--index`, refused regex, or nonexistent path).

| Command | `0` | `1` |
|---|---|---|
| `--help`, `-h`, `help`, `--version`, `-V`, `version`, `completions` | Printed to `stdout` | — |
| Bare `spoor` (no arguments) | — | *(exits `2` after printing grouped help to `stderr`)* |
| `search`, `files`, `read`, `def`, `refs`, `explore`, `graph callers`, `graph callees` | Matched / found | Nothing matched / not found |
| `graph impact`, `graph path`, `graph deps`, `graph dead`, `graph arch`, `changes symbols` | Answered (including empty answers) | **Code Graph** unavailable or query failed |
| `changes [files]` | Listed (or empty with complete **Journal**) | Empty and **Journal** is unavailable/incomplete |
| **`changes dangling` (canonical)** | **Clean (0 Dangling References)** | **One or more Dangling References found** (or graph/daemon error when unable to check) |
| `edit symbol`, `edit insert`, `edit rename`, `edit replace` | Applied or previewed cleanly | Refused (hash mismatch, precondition failed) or write error (rolled back) |
| `status`, `index status` | Usable **Index** present | No usable **Index** |
| `index [build]`, `index drop` | Succeeded (`drop` is idempotent) | Failed |
| `daemon status` | Daemon running | Daemon not running |
| `daemon start`, `daemon stop`, `setup`, `doctor`, `upgrade`, `uninstall` | Ok / healthy | Failed, unhealthy (`doctor`), or cancelled |

> **Transition guard for `changes --mode dangling`:** during `v0.6`, invoking the deprecated `--mode dangling` form emits a deprecation warning on `stderr` and retains the `v0.5` grep-style exit code (`0` = found, `1` = clean) so existing scripts do not silently invert until they migrate to `spoor changes dangling`.

### §5. Declarative Parser Architecture in `src/cli/`

Preserving [ADR-0001](0001-modular-layout.md)'s acyclic dependency DAG (zero upward imports, zero external packages), replace the per-command `while i < args.len()` parsing loops with a single declarative pure-Blood layer inside `src/cli/`:

```text
src/cli/
├── spec.blood        # CommandSpec, FlagSpec, ArgSpec, ValueKind, Visibility, static command tree
├── parse.blood       # Unified tokenizer/parser, global extraction, bundling, --flag=val, typos
├── help.blood        # Categorized root --help, per-command --help, usage error formatting
├── complete.blood    # Static completion generators (bash, zsh, fish, powershell) from CommandSpec
├── style.blood       # TTY detection, --color / NO_COLOR / CLICOLOR_FORCE, ANSI & human units
├── deprecate.blood   # Centralized deprecation notice helper (-q / SPOOR_NO_DEPRECATION=1)
├── dispatch.blood    # Route parsed CommandMatch to handlers (cli, integrate, upgrade, hook, mcp)
└── ...               # Existing thin handler modules (search, files, read, def, refs, explore, graph, changes, edit)
```

#### Parser capabilities guaranteed uniformly across every command

1. **`--flag=value` syntax:** split on the first `=` for long options (reject `=` on boolean flags cleanly with exit `2`).
2. **Short-flag bundling:** boolean short flags combine (`-iFw`, `-iq`); a short flag taking a value may either attach its value (`-C2`, `-tpy`, `-g*.rs`) or take the next token (`-C 2`, `-t py`).
3. **Uniform `--` end-of-options:** every command stops option scanning after `--` and treats all remaining tokens as positionals.
4. **Position-independent global flags:** `-d`/`--dir`, `--json`, `--color`, `-q`/`--quiet`, `--no-daemon`, and `-h`/`--help` are recognized anywhere before `--` (before or after the command/subcommand).
5. **Typo suggestions:** unknown commands, subcommands, or `--flags` compute bounded Levenshtein distance (`≤ 2`) against visible `CommandSpec` entries and print e.g. `spoor search: unknown option --budgt (did you mean '--budget'?)`.
6. **Single-source `--help` and `completions`:**
   - Root `spoor --help` renders commands grouped under clear headings (*Discovery & Reading*, *Code Graph*, *Structured Edits*, *Workspace & Index*, *Setup & Maintenance*, *Plumbing*), omitting `Hidden` and `Deprecated` entries, and ending with `Run 'spoor <command> --help' for options.`
   - `spoor <cmd> [sub] --help` and `spoor help <cmd> [sub]` print full usage, description, positional arguments, command flags, global flags, and 2–3 examples to `stdout` and exit `0`.
   - `spoor completions <shell>` walks the exact same `CommandSpec` tree to emit self-contained completion scripts for `bash`, `zsh`, `fish`, and `powershell` without maintaining parallel lists.
7. **Unified integration/admin parsing:** `setup`, `doctor`, `upgrade`, `uninstall`, `daemon`, `mcp`, and `hook` parse arguments through `parse.blood` (passing typed option structs into `spoor.integrate`, `spoor.upgrade`, `spoor.hook`, and `spoor.mcp`), eliminating duplicate argument parsers in `src/integrate/agents.blood` and `src/upgrade/upgrade.blood`.

### §6. Deprecation Policy and Phased Migration (`v0.6` → `v0.7`)

#### Deprecation contract

- **Window:** all removed/moved commands and flags remain functional as deprecated shims throughout `v0.6.x` and are removed in `v0.7.0`.
- **Warning format (`stderr`):**
  ```text
  spoor: deprecated: 'spoor impact' moved to 'spoor graph impact' (will be removed in v0.7; set SPOOR_NO_DEPRECATION=1 or -q to silence)
  ```
- **Suppression:** `-q`/`--quiet` or `SPOOR_NO_DEPRECATION=1` silences deprecation warnings while keeping fatal errors intact.
- **Zero-lag internal migration:** hooks (`src/hook/hook.blood`), embedded templates (`src/integrate/templates.blood`, including `SUBAGENT_CLI_MD`), skills (`skills/spoor/SKILL.md`, `integrations/antigravity/skills/spoor/SKILL.md`), `README.md`, and `website/docs/commands.md` migrate to canonical syntax in `v0.6.0` so users never see deprecation notices caused by `spoor`'s own integrations. Notably, `SUBAGENT_CLI_MD` shrinks from `spoor explore --graph --verbatim <sym>` to `spoor explore <sym>`.

#### Deprecation mapping table

| Legacy `v0.5` invocation | Canonical `v0.6` invocation | Transition behavior in `v0.6` |
|---|---|---|
| `spoor callers <name> [path]` | `spoor graph callers <name> [path]` | Shim + warning |
| `spoor callees <name> [path]` | `spoor graph callees <name> [path]` | Shim + warning |
| `spoor impact ...` | `spoor graph impact ...` | Shim + warning |
| `spoor path ...` | `spoor graph path ...` | Shim + warning |
| `spoor deps [file] [path] [--mode M]` | `spoor graph deps [M] [file] [-d path]` | Shim + warning (preserves legacy heuristic only on shim) |
| `spoor dead ...` | `spoor graph dead ...` | Shim + warning |
| `spoor arch ...` | `spoor graph arch ...` | Shim + warning |
| `spoor rename ...` | `spoor edit rename ...` | Shim + warning |
| `spoor replace ...` | `spoor edit replace ...` | Shim + warning |
| `spoor edit <file> <sym> [--insert-after]` | `spoor edit symbol\|insert <file> <sym>` | Detected when arg 0 is not `symbol\|insert\|rename\|replace`; shim + warning |
| `spoor drop [path]` | `spoor index drop [path]` | Shim + warning |
| `spoor changes --mode <m>` | `spoor changes <m>` | Shim + warning; **retains legacy exit code** on `--mode dangling` |
| `spoor def --outline <file>` | `spoor read <file> --outline` | Shim + warning |
| `spoor search --files-only` | `spoor search -c` / `--count` | Shim + warning |
| `spoor setup --remove` | `spoor setup remove` | Shim + warning |
| `--confirm` (on `rename`/`replace`/`edit`) | `--apply` | Shim + warning |
| `--max-tokens` | `--budget` | Kept as **silent** alias (no deprecation warning) |
| `spoor explore --graph` / `--verbatim` | `spoor explore` (default) | Accepted as silent no-ops for one cycle (note if paired with `--compact`) |

#### Phased implementation plan

1. **Phase 1 — Declarative parser, help, and style core (`src/cli/`, [#52](https://github.com/Zozi96/spoor/issues/52)):**
   - Implement `spec.blood`, `parse.blood`, `help.blood`, `style.blood`, `deprecate.blood`, and `dispatch.blood` with full unit tests (`--flag=val`, short bundling, `-d`/`--dir` conflict checks, `--` everywhere, Levenshtein typo suggestions, `--help` on `stdout` exit `0`, `NO_COLOR`/`CLICOLOR_FORCE`).
   - Route `src/main.blood` through `dispatch.blood` without changing existing handlers yet, proving zero test regressions.
2. **Phase 2 — Hybrid command tree, engine convergence, and shims ([#53](https://github.com/Zozi96/spoor/issues/53), blocked by `#52`):**
   - Wire `spoor graph <subcommand>`, `spoor edit <subcommand>`, `spoor index <build|status|drop>`, unified `spoor status`, `spoor changes <files|symbols|dangling>`, and `spoor setup [install|remove]`.
   - Enable auto-graph in `explore`/`def`/`callers`/`callees`, verbatim default + `--session`/`--seen` in CLI `explore`, `spoor.search/v2` default on CLI `--json`, `ranked` default on budgeted `search`, `-e`/`--pattern`, `-c`/`--count`, positional `<symbol>` on `read`, unified duration/ISO/ms `--since` on `changes`, and linter exit codes on canonical `changes dangling`.
   - Attach all `v0.6` deprecation shims and verify legacy E2E tests pass alongside new canonical tests.
3. **Phase 3 — Operational JSON schemas, shell completions, and ecosystem sync ([#54](https://github.com/Zozi96/spoor/issues/54), blocked by `#53`):**
   - Implement `spoor.status/v1`, `spoor.index/v1`, `spoor.daemon/v1`, and `spoor.doctor/v1` plus TTY human-unit formatting and ANSI highlighting.
   - Implement `src/cli/complete.blood` (`spoor completions bash|zsh|fish|powershell`) with smoke tests.
   - Update `src/hook/hook.blood` (`-c`, `spoor files -d <dir>`), `src/integrate/templates.blood` (`SUBAGENT_CLI_MD`, embedded `SKILL.md`, `setup.md`), `skills/spoor/SKILL.md`, `integrations/antigravity/skills/spoor/SKILL.md`, `README.md`, `website/docs/commands.md`, and E2E suites (`tests/test_cli.sh`, `tests/test_wave*.py`, `tests/test_dangling.py`, `tests/test_integrations.py`).
4. **Phase 4 (`v0.7`) — Deprecation removal ([#55](https://github.com/Zozi96/spoor/issues/55), blocked by `#54`):**
   - Delete `Deprecated` entries from `spec.blood`, `deprecate.blood` shims, and the legacy `changes --mode dangling` exit-code branch.

## Consequences and Risks

- **Zero drift between CLI, help, and completions:** adding or modifying a flag in `spec.blood` automatically updates parsing, `--help`, typo suggestions, and all four shell completion scripts.
- **Shorter, more effective agent CLI calls:** subagents without MCP get `spoor explore <sym>` (one-shot verbatim source with `--session` deduplication) and compact `v2` JSON by default, matching MCP token efficiency without memorizing `--graph --verbatim --schema v2`.
- **Breaking default shifts in `v0.6` (`v1` -> `v2` JSON, `walk` -> `ranked` plain text):** external scripts parsing `spoor search --json` expecting `v1` per-match `id` fields or path-sorted plain text will need `--schema v1` or `--order walk`. Mitigated by pre-1.0 semver, prominent release notes, and preserving `-l` as fast unranked output.
- **Shorthand collision edge cases:** bare `spoor index status` or `spoor changes files` routes to the subcommand rather than a directory named `status` or `files`. Mitigated by explicit disambiguation (`spoor index build ./status`, `-d status`) documented in `--help`.
- **Single-binary discipline maintained:** pure-Blood declarative specs add negligible binary size and compile time while keeping zero external dependencies and preserving [ADR-0001](0001-modular-layout.md)'s acyclic module graph.
