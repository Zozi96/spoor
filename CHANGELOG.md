# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- Added a [Cloud and disposable environments](https://getspoor.dev/docs/cloud) guide in English and Spanish covering setup scripts, pinned releases, checked-in agent configuration, and verification with `spoor doctor` across Claude Code on the web, GitHub Copilot, OpenAI Codex, Cursor, Dev Containers, and GitHub Actions ([#91](https://github.com/Zozi96/spoor/issues/91)).
- Added an optional git co-change history sidecar (`history.bgi`, built in the background on the daemon's compaction pool from the last 5,000 non-merge commits, skipping >30-file commits, lockfiles, and changelogs, capping 20 neighbors per file, and shared by linked worktrees from their main checkout). `graph(mode="impact")` (`spoor graph impact`) adds history as a third RRF list over already-discovered `affected_tests` (never adding files to `affected_tests`), uses it to break within-hop/confidence ties in `impacted_files`, and appends up to 5 non-linked files (`>= 3` shared commits) as `often changed together, no code link: ...` (JSON: `changed_together: [{path, commits, of}]`). Missing, damaged, newer-version, shallow (<200 commits), or non-git repositories fall back cleanly and `spoor index status` / `spoor status` report `history:` ([#90](https://github.com/Zozi96/spoor/issues/90)).
- Added `--base <ref>` to `spoor changes files|symbols|dangling`, `spoor graph impact --changed`, and MCP `workspace_changes` / `graph(mode="impact", changed=true)` to compare the merge base of `<ref>` and `HEAD` against the live files on disk (including staged, unstaged, and untracked files, without picking up newer commits on `<ref>`). Answers begin with `compared with <ref> (merge base <short>) and the files on disk` (JSON adds `base` and `merge_base`), use `spoor.git` under ADR-0012 (`--no-renames`, `ls-tree -z`, single `cat-file --batch`, daemon in-memory blob cache), enforce limits of 2,000 changed files / 64 MiB of old contents, and include live references to removed **Definitions** / deleted files in `impact --changed --base`. `dangling --base` in a folder also finds uses of what another folder lost, what could not be compared is named or counted in the note, and `--base` with `--since`, `--deleted` or `--removed-def` is refused. Without `--base`, text output says since when it is complete, in UTC, and advises `--base <default>` when the branch already had commits of its own as the daemon began to watch ([#89](https://github.com/Zozi96/spoor/issues/89)).
- Added an optional, strictly sandboxed `git` helper (`src/git/`) that resolves `git` only from absolute `PATH` directories outside the repository asked about and the one of the current folder, scrubs inherited git/pager/config environment variables, neutralizes `core.fsmonitor`, `core.hooksPath`, `core.pager`, `diff.external`, `textconv`, `filter.*`, and `log.showSignature` (or does not run git, and says so, when a filter cannot be turned off because of its name), allows no protocol to the network, enforces `safe.directory` and rejects `core.worktree` redirects, validates refs once via `--end-of-options`, enforces per-call timeouts and output caps, and never runs in hooks. `spoor doctor` now reports the resolved `git` path and version (or `not found`) in both text and JSON ([ADR-0012](docs/adr/0012-optional-git-helper.md), [#88](https://github.com/Zozi96/spoor/issues/88)).
- New linked git worktrees of an indexed, watched main checkout now inherit indexing automatically in the background at `SessionStart` and MCP `initialize` (announced in the session note, one build at a time on the daemon's compaction pool; respects `SPOOR_WORKTREE_INDEX=0`, `spoor index unwatch` on main, `spoor index drop` in the worktree via a `dropped` marker, and bare repositories; searches and **Code Graph** calls report `"the index of this worktree is being built"` while running) ([ADR-0013](docs/adr/0013-worktree-auto-index.md), [#83](https://github.com/Zozi96/spoor/issues/83)).
- Linked git worktrees now store their **Index** in the worktree's own git folder (`<gitdir>/spoor/`) on POSIX so the worktree stays clean and `git worktree remove` deletes the Index with it without `--force`, falling back to the user cache on Windows or read-only git folders with daily daemon cleanup for deleted worktrees ([#82](https://github.com/Zozi96/spoor/issues/82)).
- Claude Code setups and the plugin now register a `SubagentStart` hook (`spoor hook subagent-start --agent claude`) that tells each subagent in an indexed repository to pass its own `session="agent-<id>"` over the shared MCP connection so it does not receive `[in context: ...]` references for source only its parent saw ([#80](https://github.com/Zozi96/spoor/issues/80)).

### Changed

- `graph(mode="explore")` (`spoor explore`) now recognizes pasted stack traces across 10 language formats (Python, pytest, JS/TS, Go, Rust, Java/Kotlin/Scala, C#, Ruby, PHP, and Blood), stripping surrounding log prefixes, ANSI colors, quote bars, and caret lines while handling Windows paths, `file://`, percent-encoding, and `webpack:///./` prefixes. It matches paths by longest common suffix from the right (tie-breaking on **Definition** name, then on the folder that was asked for; what is still ambiguous lists up to 4 `candidates` and counts the rest), orders frames innermost-first (root cause first for chained errors, collapsing recursion with `× N`), emits the raising **Definition** first (marking the trace line with `>` only when the name matches, flagging moved/gone/ambiguous/outside frames), stays compatible with **Session** **In Context** deduplication, supports `spoor explore -` for stdin, gives the same frames without an **Index** (and with `--scan`), and emits `query_kind: "stack_trace"` with `frames: [{path, line, name, def_line, status, candidates, omitted_candidates}]` in JSON ([#87](https://github.com/Zozi96/spoor/issues/87)).
- `graph(mode="explore")` (`spoor explore`) now ranks questions in words (and mixed symbol-plus-prose questions) in two stages without adding data to the **Index**: stage one nominates the top 25 files from **Index** trigrams and path words using stemmed tokens and integer IDF (demoting tests, vendored/generated files, and fixture folders), and stage two scores top-of-file and per-**Definition** pieces (capped at 150 lines) with deterministic integer BM25 (`k1=1.2, b=0.75`), keeping at most 2 pieces per file until 5 distinct files are shown. Replies start with `question in words: ranked by ...` (naming any words found nowhere and flagging `weak match` when coverage is low), and JSON adds `concept: {words, missing, weak}` ([#86](https://github.com/Zozi96/spoor/issues/86)).
- `graph(mode="impact")` (`spoor graph impact`) now ranks `affected_tests` by evidence instead of path order: it fuses **Code Graph** reachability with Index-nominated symbol names (capped at the 64 rarest names by posting-list size, verified as whole words in live files before listing) and path word overlap using integer reciprocal rank fusion (`k=20`), moves test support files without test definitions or test-like filenames into a trailing `test support (N)` group, adds `reasons` (and `confidence: "none"` / `hop: 0` for non-graph path-only matches) to JSON entries, prints concise `names ...` summaries in text output, and counts the test files that the **Budget** leaves unread (`unread_tests` in JSON) ([#85](https://github.com/Zozi96/spoor/issues/85)).
- The mascot is now part of the picture at the top of the README and of the website's home page: the hound follows the paw prints to the two files that match.

### Fixed

- Daemon RPC waits are now bounded below client timeouts (answering `"the daemon is busy (no answer in N ms)"` when stalled), the maintenance loop always checks `daemon.info` and exits after 30 s if the registry stops answering, daemon stderr (including `blood trap:` lines) is captured in `daemon.log` and surfaced by `spoor doctor`, `graph(mode="explore")` no longer holds the shared session-memory mutex across the whole query, and `spoor daemon status --json` tells how much memory the daemon takes (`rss_bytes`, on Linux) and, per repo, what for: `overlay_bytes`, `graph_overlay_bytes`, `mapped_bytes`, and `graph_bytes`. On Linux the daemon now also gives back the memory that it has no use for: after six rounds of 1,500 changed files in Django it stays at 86 MB, where it kept 286 MB for good ([#81](https://github.com/Zozi96/spoor/issues/81)).
- Linked git worktrees are now isolated from enclosing repositories: nested linked worktrees are skipped as noise (use `--include-noise` to include them), so file counts go down in repositories with worktrees inside, and upward Index lookup stops at a linked worktree boundary so a worktree never uses its main checkout's Index ([#79](https://github.com/Zozi96/spoor/issues/79)).
- Explicitly targeting a folder excluded by an enclosing **Index** (for example an ignored `node_modules/` folder or a noise directory) returned empty results (or a misleading stale-index hint) instead of reading the folder directly; searches, `files`, `def`, `refs`, `explore`, and `callers` now fall back to reading the folder with an explanation (`the Index leaves out <dir> (ignore rules or noise)`), graph-only modes report the gap, `changes` reports `complete=false`, and the `SessionStart` hook stops claiming the Index is active for it ([#78](https://github.com/Zozi96/spoor/issues/78)).
- The daemon could hang for every repository when two repositories attached at the same time, because spawned per-repo actors could pull each other's initialization state from the shared channel and leave swapped task handles in the registry ([#77](https://github.com/Zozi96/spoor/issues/77)).
- On the Spanish home page of the website, the headline was cut off at the right and its capitals lost the tips of their accents.

## [0.11.4] - 2027-01-01

### Changed

- Built with Blood **0.0.30** (pin updated from 0.0.28, with 0.0.29 not adapted separately): workflow checksums and `package.lock` moved to the official 0.0.30 release. The watcher operations in `pkg/watch` now require `std.os.Libc`, so `RepoState.attach`, `RepoState.attach_with_log`, `RepoState.close` and `RepoState.try_reopen_watcher` in `src/daemon/repo_state.blood` declare it in their `needs`. No index-format change.

## [0.11.3] - 2026-12-31

### Fixed

- `spoor explore --budget 0` (unlimited **Budget**) and large `--budget` values near `u64::MAX` overflowed `u64` arithmetic in `render_explore` and could crash the daemon ([#61](https://github.com/Zozi96/spoor/issues/61)).
- Unchecked `u64` arithmetic overflowed (`integer_overflow`) on large numeric flags and MCP arguments in `spoor search -C`/`-A` (and `search_code`), `spoor read -C` (and `read_code`), `spoor graph impact --budget`, `spoor changes` / `spoor changes dangling --budget`, and `spoor daemon status` after `spoor daemon start --cache-mb` near `u64::MAX`; all paths now saturate or scale safely, and byte formatting handles `TB` up to `u64::MAX` ([#62](https://github.com/Zozi96/spoor/issues/62)).
- Plain-text `spoor graph callees` and `spoor explore` (and MCP `graph(mode="callees"|"explore")`) paired each callee's file path with the caller's call-site line instead of the callee's **Definition** line ([#63](https://github.com/Zozi96/spoor/issues/63)).
- **Structured Edit** commands accepted conflicting `--apply` and `--dry-run` together (now exit `2`) and ignored `--expected-hash` / `expected_hash` when applying (`--apply` or MCP `confirm: true`) or when multiple files matched; precondition hashes are now enforced on both CLI and MCP `edit_code` ([#64](https://github.com/Zozi96/spoor/issues/64)).
- **Structured Edit** writes and rollbacks replaced files without preserving POSIX permission bits (such as `0755` executables and `0600` files); original permissions are now preserved across apply and rollback ([#65](https://github.com/Zozi96/spoor/issues/65)).
- `spoor edit replace` (`batch_replace`) did not match per-line `^`/`$` anchors on lines 2+ or CRLF lines, and capture replacements (`$1`) on non-UTF-8 files fell through to literal `$1`; multiline anchors now match per line and byte-level capture expansion preserves non-UTF-8 bytes ([#66](https://github.com/Zozi96/spoor/issues/66)).
- `spoor edit rename` (`rename_symbol`) missed live daemon **Code Graph** **Definition** collisions, skipped `-g`/`-t`/`-T` path filters on single-file targets, and rejected renaming into dashed identifiers (e.g. `my_helper` → `my-helper`) in Shell and PowerShell files while still rejecting them in other languages ([#67](https://github.com/Zozi96/spoor/issues/67)).
- `spoor edit symbol` and `spoor edit insert` (`edit_symbol`, `insert_after_symbol`) inserted bare LF newlines into CRLF (`\r\n`) files; edited and inserted bodies now normalize to the target file's line endings ([#68](https://github.com/Zozi96/spoor/issues/68)).
- CLI `spoor search --expr` (and `--and`/`--not`) emitted fabricated **Near Miss** (`did you mean:`) suggestions on few matches, and `--expr ""` fell through to treat a positional path as the pattern in `.`; boolean/proximity **Queries** now skip **Near Miss** explanation (matching MCP) and empty `--expr` exits `2` (`empty query expression`) ([#69](https://github.com/Zozi96/spoor/issues/69)).
- Parent CLI commands without a default subcommand (`spoor graph --`, `spoor daemon --`, `spoor edit --`) fell through to an internal `unhandled command` error instead of listing expected subcommands, `-V`/`--version` before a command was silently ignored, and global flags placed before a command or default subcommand (such as `spoor setup --json --dry-run`, `spoor --dir /tmp daemon status`, `spoor --json daemon start`, and `spoor --no-daemon index drop`) bypassed per-command flag restrictions ([#70](https://github.com/Zozi96/spoor/issues/70)).
- Blazor `.razor` **Definitions** inside `@code { ... }` and `@functions { ... }` blocks were missing from the live lexical scanner used by **Surgical Read** (`spoor read --outline` / `spoor read <file> <symbol>`), `spoor def --no-graph`, and **Structured Edits** ([#71](https://github.com/Zozi96/spoor/issues/71)).
- `spoor graph impact <file>` (and MCP `graph(mode="impact")`) invoked from a subdirectory did not resolve relative file targets against the subdirectory prefix in the **Code Graph** ([#72](https://github.com/Zozi96/spoor/issues/72)).
- **Surgical Read** (`spoor read` / `read_code`) failed on filenames containing `#L` (such as `weird#L1.py`) and did not reject `<file>#L<line>` or `:<line>` combined with `--outline` or `--symbol` as a usage error (exit `2`); `spoor search --max-line-chars` for small widths (`1`–`18`) corrupted short lines with leading `...` without shrinking them ([#73](https://github.com/Zozi96/spoor/issues/73)).

## [0.11.2] - 2026-12-31

### Added

- spoor has a mascot: a bloodhound detective with a deerstalker and a magnifying glass. You meet it in the README, on the website and its 404 page, and when you share a link to the site. The paw is still the logo, and the trail that the hound follows. The new [mascot page](https://getspoor.dev/docs/mascot) shows every pose, says when to use it and has the files to download.

### Changed

- `spoor graph dead` and `graph(mode="dead_code")` look for each candidate in the live text of every indexed file before they list it. The header and `--json` say how many were ruled out that way (`named_elsewhere`), and how many could not be confirmed (`unconfirmed`, `unread_files`). It takes a moment longer than the other `graph` commands, as it reads the repository.

### Fixed

- `spoor graph dead` listed **Definitions** that are in use. It went by calls and inheritance alone, so a property that is read, a callback, a decorated function, a class named in a template or a test that a framework finds all looked dead. For Django 6.0 it listed 12,727 **Definitions**, and now 184.
- `spoor graph impact` printed `\n` as text after "more file importers", and ran the next line into it.

## [0.11.1] - 2026-12-30

### Changed

- `edit_symbol` and `insert_after_symbol` (`spoor edit symbol`, `spoor edit insert`) refuse a **Definition** in a Tier 2 language when they cannot tell where it ends, such as a Lua function closed by `end`. They took its first line for all of it.
- `spoor doctor --json` has the remarks and pending steps of each agent in a new field, `notes`.
- `spoor setup` for OpenCode and Hermes Agent installs plugins that also tell spoor when a conversation was compacted. Run `spoor setup` again to get them.

### Fixed

- A **Definition** was cut to its first line when braces came before its body: `interface{}` and `struct{}` in Go signatures, object types and destructured parameters in TypeScript, default values such as `o = {}` in JavaScript, `Foo<{ N }>` in Rust, `needs { ... }` in Blood, and similar ones in C++, Dart, Kotlin, Java and Zig. Reading gave only the signature, a **Structured Edit** left the old body behind or inserted code inside of it, and the **Code Graph** lost the calls in the body. An existing **Index** gains those calls after `spoor index --rebuild`.
- A constant, type or method without a body reached to the end of the next **Definition** with braces, so replacing it with a **Structured Edit** deleted that one as well. An arrow function whose value takes several lines was cut to the first of them.
- `spoor doctor` said `ok` when the word "spoor" was anywhere in a config, even without spoor's MCP server or hooks. It now looks for the entries, and mentions missing hooks and files that differ from what setup installs.
- After a compaction in OpenCode or Hermes Agent, spoor kept answering `[in context]` for results that the model no longer had.
- The daemon confirmed that a repository was attached while another request, or the restore at its start, was still attaching it. The repository could then be missing from `spoor daemon status` for some seconds. `spoor hook session-start` now waits at most 2 seconds for its repositories, which go on attaching in the daemon; it could wait 10 for each.
- A daemon whose `daemon.info` was deleted, or replaced by that of another daemon, kept running for good when it watched a repository, and `spoor daemon stop` could not find it. It now exits within seconds.
- The hook redirected a built-in `Grep` with `-o`, which asks for only the matching parts, to a search that returns whole lines.
- On Windows, `spoor setup` stopped with "HOME is not set", and the hook did not find Claude Code's settings, when only `USERPROFILE` was set, as is usual there.

## [0.11.0] - 2026-12-30

### Added

- `spoor setup` and `spoor doctor` now support Factory Droid as `--agent droid` (also `factory`): the MCP server in `~/.factory/mcp.json`, hooks in `~/.factory/settings.local.json`, the skill, and a managed block in `~/.factory/AGENTS.md`. With `--scope project` they go to `.factory/` and the repository's `AGENTS.md`. The hooks add the session-start note and, when the session runs at High autonomy, send `rg`, `grep`, `find` and `fd` commands to spoor.

### Changed

- Built with Blood **0.0.28** (pin updated from 0.0.26; 0.0.27 skipped): workflow checksums and `package.lock` moved to the official 0.0.28 release. No source changes were needed. No index-format change.
- In an interactive terminal, `spoor setup` now asks whether to allow spoor's five read-only tools in Claude Code, and says that `Read(...)` deny rules do not apply to them. No is the default. It does not ask in scripts, with `--dry-run`, or when a rule already allows, denies or asks about them; `--allow-tools` still allows them without asking.
- `spoor setup` and `spoor doctor` now support Devin Desktop, the new name of Windsurf, and Devin CLI as `--agent devin`; `--agent windsurf` still works. Setup writes `~/.config/devin/mcp_config.json` (`%APPDATA%\devin\` on Windows), and also `~/.codeium/windsurf/mcp_config.json` when that folder exists. With `--scope project` it writes `.devin/mcp_config.json` and `.devin/rules/spoor.md`. Integrations recorded as `windsurf` are kept as `devin`, and running setup again in a project removes what spoor had written in `.windsurf/`. In `spoor doctor --json` the agent's `name` is now `devin`.

### Fixed

- `spoor setup` did not detect new installations of Devin Desktop, which have neither the `~/.codeium/windsurf` folder nor the `windsurf` command.

## [0.10.0] - 2026-12-30

### Added

- Spanish (`es`) i18n documentation and UI on the documentation website (`website/i18n/es/`).
- Persistent watched-repo registry (`watched.tsv`, mode `0600`) in the daemon runtime directory: pinned watched repositories are restored asynchronously on daemon startup (pruning missing or unwatched entries), and `spoor uninstall` removes `watched.tsv`, `daemon.log`, and `daemon.log.1`.
- `SPOOR_MAX_WATCHED_REPOS` (default `16`, `0` = unlimited) capping simultaneously pinned watched repositories via LRU eviction of the oldest pinned repo without writing `nowatch` or removing it from `watched.tsv`.
- Bounded local daemon log (`daemon.log`, mode `0600`, rotating to `daemon.log.1` at `1 MiB`) recording lifecycle, watcher, persist, eviction, and compaction events.
- Additive health and environment-mismatch diagnostics across `spoor doctor` (`spoor.doctor/v1`), `spoor daemon status` (`spoor.daemon/v1`), `spoor status` (`spoor.status/v1`), `spoor index status` (`spoor.index/v1`), and MCP `index_manage(action="status")`: `watcher_healthy`, `watch_errors`, `degraded_repos`, `env_warnings` (`cache_root` and `SPOOR_CACHE_MB` mismatches), `recent_errors`, `cache_root`, and `log_path`.
- Non-blocking daemon warm-up on MCP `initialize` for indexed watched workspaces discovered from `rootPath`, `rootUri`, `workspaceFolders`, and `cwd` (never auto-indexes unindexed repos; skipped when `SPOOR_NO_DAEMON=1`).

### Changed

- Unified the Linux daemon runtime directory to `$XDG_CACHE_HOME/spoor` → `$HOME/.cache/spoor` (no longer alternating with `$XDG_RUNTIME_DIR/spoor`) and replaced the shared `/tmp/spoor-runtime` fallback on Linux and macOS with per-user `/tmp/spoor-runtime-<user>`. `SPOOR_RUNTIME_DIR` still overrides it.
- Replaced the single-owner daemon repo actor with dynamic per-repo actors managed by a registry actor (eliminating cross-repo head-of-line blocking), served `OP_PING` lock-free from a shared summary map, and moved segment compaction to a 2-worker background compaction pool.
- `spoor daemon stop` and version-mismatch restarts now also stop any legacy Linux `$XDG_RUNTIME_DIR/spoor` daemon; `ensure_running` polls version-mismatch shutdown up to `3 s` before spawning a replacement, and `install.sh` stops existing/legacy daemons before replacing the binary and restarting (so same-version reinstalls always start a fresh daemon).

### Fixed

- Added automatic recovery for dead filesystem watcher streams: reopens the watcher with exponential backoff (`2 s..60 s`), runs fallback reconciles every `2 s`, marks the repo degraded (`watcher_healthy: false`, `watch_errors`), and disables seamless session tracking until recovered.
- Filtered noise directories (`obj`, `.pytest_cache`, `.mypy_cache`, `.ruff_cache`, and `bin` unless directly under `src`) in `watch_ignore_list` and before directory-delete/reconcile checks (`is_noise_dir_path`) while preserving `.gitignore` handling.
- Closed the index-build/reload edit race by reconciling on attach (`skip_reconcile: false`) for `OP_RELOAD`, `spoor index watch`, and MCP `index_manage(action="watch")`.
- Added exponential backoff (`2 s..300 s`) and warning logging on overlay persist and compaction failures.

## [0.9.0] - 2026-12-29

### Added

- `install.sh` now starts the background daemon (`spoor daemon start`, fail-open) by default after installation; pass `--no-daemon` or set `SPOOR_NO_DAEMON=1` to opt out.
- PowerShell installer `install.ps1` for Windows x64 (`irm https://raw.githubusercontent.com/Zozi96/spoor/main/install.ps1 | iex`) with full security parity with `install.sh` (TLS 1.2+, fail-closed SHA-256 check, pre-extraction ZIP inspection, atomic swap, User `PATH` update, auto `spoor setup`, default `spoor daemon start`, and `-Version`/`-Dir`/`-Repo`/`-Archive`/`-Checksums`/`-NoSetup`/`-NoDaemon`/`-NoPath` options), covered by offline suite `tests/test_install.ps1` in Windows and release CI.
- `spoor upgrade` now restarts the daemon with the upgraded binary and re-attaches any previously watched repositories automatically (unless `SPOOR_NO_DAEMON=1`).

## [0.8.0] - 2026-12-29

### Added

- Background watch mode active by default on every indexed repository (`<idx_dir>/nowatch` opt-out marker): indexed repositories stay pinned in the global daemon without idle eviction, continuously draining filesystem events and auto-persisting/compacting `delta.bgi`, `graph_delta.bgi`, and `base.bgi` even with zero queries.
- CLI subcommands `spoor index watch [path] [--local] [--json]` (auto-builds when unindexed, clears `nowatch`, and pins the repo in the daemon) and `spoor index unwatch [path] [--json]` (writes `nowatch`, flushes pending overlays, and closes the watcher cleanly), plus `watching` / `watch_enabled` fields in `spoor status`, `spoor index status`, `spoor index build --json`, and `spoor daemon status`.
- MCP `index_manage` actions `"watch"` and `"unwatch"` (and `attached, watching` / `watch: disabled` reporting in `action: "status"`), plus `OP_WATCH` and backward-compatible `pinned` status in daemon `OP_PING`.
- `SessionStart` hooks now attach and pin watched indexed repositories (including all indexed folders in multi-root `workspacePaths`/`workspace_roots` workspaces) while still never auto-indexing unindexed repositories.

## [0.7.0] - 2026-12-29

### Removed

- **Breaking:** the migration of the legacy index directory (under the former name) to `<repo>/.spoor/`, and the special handling of that directory in the walker and the daemon watcher. An **Index** still under the former name is no longer found: delete the old directory and run `spoor index` ([ADR-0004](docs/adr/0004-rename-to-spoor.md)).
- The handling of the legacy SQLite `index.db` format. No spoor release has written one, so it could only arrive through that migration.

## [0.6.1] - 2026-12-29

### Added

- `bench/explore_eval.py` saves the tool and arguments of each call that Claude Code refuses (`denials`), and `run` and `report` show them. Only their number was kept, so the one denial of the Phase 2 battery cannot be explained from its count ([#49](https://github.com/Zozi96/spoor/issues/49)).

### Fixed

- `callers`, `callees`, `refs` and `def` accept a name in one file or folder, such as `django/utils/timezone.py::is_naive`, through MCP and the CLI, with or without an **Index**. `explore` already did, and suggested that form, but these refused it as a path: in the Phase 2 battery the refusal cost a turn in 2 of the 3 runs of one `impact` task. The path narrows the **Definitions**; `refs`, and `callers` without an **Index**, still list every use of the name ([#49](https://github.com/Zozi96/spoor/issues/49)).
- The held-out task `ruff-impact-full-line-range` no longer requires `commented_out_code.rs`, whose only calls to `full_line_range` are in its `#[cfg(test)]` module, while the prompt asks for production callers. All 9 runs of the Phase 2 battery had failed for leaving it out; the published verdicts are not changed here ([#49](https://github.com/Zozi96/spoor/issues/49)).

## [0.6.0] - 2026-12-29

### Changed

- Breaking CLI redesign ([ADR-0011](docs/adr/0011-cli-redesign.md), [#51](https://github.com/Zozi96/spoor/issues/51)–[#55](https://github.com/Zozi96/spoor/issues/55)): replaced the flat command layout with a hybrid command tree. Daily commands remain top-level (`search`, `files`, `read`, `def`, `refs`, `explore`, `status`, `doctor`, `upgrade`), while specialized families nest under `spoor graph <callers|callees|impact|path|deps|dead|arch>`, `spoor edit <symbol|insert|rename|replace>`, `spoor index [build|status|drop]`, `spoor changes [files|dangling|symbols]`, `spoor setup [install|remove]`, and `spoor daemon <status|stop|start>`.
- Converged CLI defaults with MCP: `spoor search` now defaults to `--order ranked` (except `-l`, which streams fast without ranking) and `--json` schema `v2` (`--schema v1` opts into legacy v1); `spoor explore` defaults to verbatim on-disk source + **Code Graph** (`--compact` for metadata, `--no-graph` for lexical fallback, `--session`/`--seen` supported on the CLI); `spoor def`, `spoor graph callers`, and `spoor graph callees` use the **Code Graph** automatically when indexed.
- Renamed `spoor search --files-only` to `-c`/`--count`, moved `spoor def --outline <file>` to `spoor read <file> --outline`, allowed positional `spoor read <file> [symbol]`, switched `spoor changes dangling` to canonical linter exit codes (`0` clean, `1` dangling references found), unified `spoor changes --since` to accept durations (`2h`, `30m`), ISO dates (`YYYY-MM-DD`), or epoch milliseconds, and removed `looks_like_dir_arg` / positional-path shims (`files <query> <path>`, `search --expr ... <path>`) in favor of `-d`/`--dir`.
- Built with Blood **0.0.26** (pin updated from 0.0.25): workflow checksums and `package.lock` moved to the official 0.0.26 release, with `walk` `OsPath` entries converted at the `src/files/` boundary. No index-format change.

### Added

- Declarative CLI registry and POSIX/GNU flag parser supporting short-flag bundling (`-iFw`, `-C2`), `--flag=value`, global flags (`-d`/`--dir`, `--json`, `--color auto|always|never`, `-q`/`--quiet`, `--no-daemon`) in any position, `-e`/`--pattern` for dash-prefixed patterns, `NO_COLOR`/`CLICOLOR_FORCE` color discipline (never emitting ANSI in `--json` or `-l`), per-subcommand `--help`, and typo/nested-subcommand hints (e.g. `spoor impact` → `did you mean 'spoor graph impact'?`).
- Operational JSON schemas (`spoor.status/v1`, `spoor.index/v1`, `spoor.daemon/v1`, `spoor.doctor/v1`) across `status`, `index [build|status|drop]`, `daemon status`, and `doctor`, plus `spoor index drop --dry-run`.
- Spec-generated shell completions via `spoor completions <bash|zsh|fish|powershell>`.
- Synced hooks, embedded templates, skills (`SKILL.md`), README, and docs site to the canonical CLI syntax.

### Removed

- Removed legacy top-level command aliases (`callers`, `callees`, `impact`, `path`, `deps`, `dead`, `arch`, `rename`, `replace`, `drop`), flat `spoor edit <file> <symbol>`, and redundant/legacy flags (`--files-only`, `def --outline`/`--graph`, `refs --graph`, `explore --graph`/`--verbatim`, `edit --confirm`, `setup --remove`, `changes --mode`). `--max-tokens` remains accepted as a silent alias of `--budget`.

### Fixed

- `graph(mode="impact")` replies are smaller and carry less speculation (#49). A definition or file reached only through a `name_match` edge is reported but no longer expanded, so weak caller chains stop exploding at hops 2–3; a file reached purely as a file importer expands at most once. In text, file importers are enumerated up to 8 per section and the rest are summarised in one line (`--json` keeps the full kept list), and a file's `via` chain no longer repeats the file's own path at its end. Measured on the retired ADR-0010 corpora: ruff `method_visibility` impact reply 6,095 → 2,142 chars, typeorm `isDefaultColumnPrecision` 6,760 → 5,398 chars, with `callers` replies unchanged.
- The MCP server instructions and the `graph` tool description now say that `impact` seeds on definitions only: for attributes, constants and flags it cannot see reference sites, so those impact questions belong to `refs`/`search_code`, and direct impact belongs to `callers`.

## [0.5.2] - 2026-12-28

### Fixed

- `spoor setup` keeps the skill when two Claude Code profiles (`CLAUDE_CONFIG_DIR`) share their `skills` folder through a link. Setting up the second profile wrote the skill and then deleted it as the first one's old copy. A shared `CLAUDE.md` keeps its `--subagent-snippet` block too.
- `spoor setup` and `spoor setup --remove` edit a config that is a link, such as one kept in a dotfiles folder, where it is kept. They replaced the link with a copy, and the original was no longer updated. A link into a folder that cannot be reached is reported, and so is a link that leads out of the project with `--scope project`; neither file is changed.
- `spoor setup` keeps the permissions of the configs it edits. One that only its owner could read became readable by everyone.

## [0.5.1] - 2026-12-28

### Fixed

- **Hermes Agent:** the plugin asks Hermes for the session's folder (`ctx.session_cwd()`). The gateway serves every session from one process whose `TERMINAL_CWD` is the home folder by default, so searches with a relative path were not redirected and session start sized up the home folder instead of opening the repository's **Index**. A hook that outlives its time limit no longer holds up the session.
- **Hermes Agent:** a redirect names the MCP tool as Hermes does (`mcp__spoor__search_code`, `mcp__spoor__find_files`), and says how to call it when Hermes keeps it out of the tool list.
- Counting files to decide whether an unindexed folder is worth an **Index** stays on the folder's own volume and checks its deadline in every folder. It could enter a network mount and block there for 30 seconds, whatever the limit. Hooks no longer size up the home folder, or the folders above it, at all.
- The daemon refuses a relative repository path. When a search could not tell its own full path, the daemon resolved `.` against the folder it was started in and answered with matches from that repository. `spoor index` and `spoor drop` without a path named the wrong repository to the daemon the same way.
- An existing `.spoor/` without a `.gitignore` gets one the next time its **Index** is written, so indexes made before 0.5.0 stop showing up as untracked files. A `.gitignore` that is there is kept as it is.

## [0.5.0] - 2026-12-28

### Changed

- New indexes are stored in the repository at `<repo>/.spoor/` by default, with a self-ignoring `.gitignore` (`*`) so git stays clean and the index travels with the repository. `SPOOR_CACHE_DIR` still overrides the location to the user cache; an existing cache index with no local `.spoor/` is kept (no forced re-index), and a repository where the local index directory cannot be created or written falls back to the cache automatically ([#50](https://github.com/Zozi96/spoor/issues/50)).

### Added

- Tier 1 Blazor `.razor` language support (`-t razor`, component definitions from PascalCase filenames, `@using` imports, `@inherits` edges, `@inject` type hints, `<ChildComponent />` call edges, and `@code` / `@functions` C# methods).
- Strict MCP unknown-argument validation across all seven tools and `search_code` `also` entries (returning actionable hints such as `'query' or 'globs'` when `pattern` is passed to `find_files`), plus a guard that fails fast with an explicit message if a plugin host launches `spoor mcp` with `cwd` set to the spoor plugin directory and `path` is omitted.

### Fixed

- Explicit searches and file listings under hidden subpaths (such as `/repo/.agents/skills/...` or `/repo/.github`) now match `--scan` and `rg` behavior across index, daemon, and `explain`: non-hidden children under the targeted folder are searched directly while nested dotfiles remain skipped unless `hidden` is set, eliminating false `index stale (+N new)` diagnostics.
- Separated `find_files` omitted-file notices for CLI (`query/-g/-t`, `--max-files` / `--budget`) vs MCP (`query/globs/types`, `max_files` / `budget`), exposed `fresh` in the `search_code` MCP `inputSchema`, and replaced `across 0 files` with `in shown files` when omitted matches belong to already-shown files.
- Filtered ubiquitous BCL/LINQ/stdlib qualified method names (`Select`, `Where`, `Trim`, `ToList`, `map`, `filter`, etc.) out of blind repo-wide `CONF_NAME_MATCH` fan-out in the **Code Graph** builder while preserving same-file, import-resolved, inheritance, explicit `Type.Method`, and receiver-matched resolution.
- Honored `XDG_CACHE_HOME` on macOS in `cache_root()` (matching Linux and Windows), and updated Antigravity rules and MCP `initialize.instructions` to clarify when to pass `path`.

## [0.4.0] - 2026-12-28

### Changed

- Head-to-head rival benchmarks against CodeGraph, `codebase-memory-mcp`, Semble, Serena, and Claude Code + LSP are published in [BENCHMARKS.md](BENCHMARKS.md) and `website/data/benchmarks/` ([#41](https://github.com/Zozi96/spoor/issues/41), [#48](https://github.com/Zozi96/spoor/issues/48)): always-loaded MCP schema overhead, cold index build time and disk footprint, warm query latency, output tokens, hit rates, and a seven-arm `smoke4` agent-loop subset, with rival versions pinned.
- `spoor setup` now configures Gemini CLI, GitHub Copilot (VS Code / CLI / JetBrains), Windsurf, Kiro, and Qwen Code in addition to the existing agents, and offers an opt-in, marker-delimited `--subagent-snippet` for `CLAUDE.md` / `AGENTS.md` ([#48](https://github.com/Zozi96/spoor/issues/48)).
- Added explicit on-demand `spoor upgrade` with pure-Blood SHA-256 verification against release `SHA256SUMS` and atomic binary replacement; it performs zero background network checks ([#48](https://github.com/Zozi96/spoor/issues/48)).
- Release CI now generates SLSA build provenance attestations for published archives, graduates Windows x64 out of beta to `spoor-X.Y.Z-windows-x86_64.zip`, and documents the supported platform matrix honestly (Blood `0.0.25` has no `macos-x86_64` or `windows-arm64` targets) ([#48](https://github.com/Zozi96/spoor/issues/48)).
- Added the opt-in experimental `spoor hook prompt-context` (`spoor setup --agent claude,codex --prompt-context`) for a `< 10 ms` `UserPromptSubmit` structural excerpt that stays silent and non-blocking on trivial prompts, malformed input, unindexed repositories, and a stopped daemon ([#47](https://github.com/Zozi96/spoor/issues/47)). The paired A/B did not show a net USD win and recorded a `+4.1%` final-context regression, so the flag stays opt-in and is not recommended by default.
- ADR-0010 Phases 0–5 are recorded as implemented; the open Phase 2 `impact` optimization remains tracked in [#49](https://github.com/Zozi96/spoor/issues/49) ([#42](https://github.com/Zozi96/spoor/issues/42)).
- Iteration 3c for [#44](https://github.com/Zozi96/spoor/issues/44): replaced JSON-sized skeleton/header byte overestimates in text-mode `render_explore` with accurate text-line accounting (reclaiming ~1.5–2 kB of phantom budget per call within the same 3,000-token **Budget**), added <= 12-line tail grace (plus 1–2 line omitted-notice avoidance) so functions do not chop off tiny tails that trigger follow-up `Read` turns, raised non-container multi-focal caps to `(100 lines, 4,200 B)`, callee caps to `(80 lines, 3,200 B)`, and leaf-caller caps from 5 to 6, and updated MCP `initialize.instructions` and `RULE_MD` to guide follow-up multi-symbol `graph(mode="explore")` batching instead of serial `Read` loops.

- `graph(mode="explore")` (and CLI `--graph --verbatim`) spends its **Budget** so that one reply can close the question ([#44](https://github.com/Zozi96/spoor/issues/44)), within the same 3,000 tokens:
  - The whole body of each **Definition** asked for comes before any neighbour, and before callees matched only by name; a body that cannot fit keeps its cap.
  - Every caller is listed when they fit: the first ten with the text of the call, the rest grouped by file. Headers say `K of N` when a list is cut, and callers end with `+N more callers`.
  - A `text check` line compares a complete caller list with the text of the **Index**, documentation and configuration included, and shows each occurrence that no call edge covers. It says when it was skipped, and how many large non-code files it did not read.
- `graph(mode="explore")` shows how the functions it is asked for connect when the path between them is longer than two calls and goes through calls matched only by name ([#44](https://github.com/Zozi96/spoor/issues/44)): the path, with the **Edge Confidence** of each step, and the bodies in its middle, ahead of other neighbours and within the same **Budget**. Such a step is followed only when one production function of the **Index** carries that name, and, for a one-word name such as `join` or `get`, when at most 16 calls match it. The path searches of one reply share their working memory, so replies that name several functions take less time than before.
- The **Code Graph** keeps a call to a method name that more than 16 **Definitions** share when the receiver is named after one type: `column.build()` leads to `ColumnMetadata.build` ([#44](https://github.com/Zozi96/spoor/issues/44)). The receiver must be the first or last whole words of the type name, in at least four letters; nothing is recorded when two types are equally close, or from production code into tests. The **Edge Confidence** is `name_match`. An existing **Index** gains these calls after `spoor index --rebuild`.
- `graph(mode="explore")` with several names says which **Definitions** of the same name it leaves out, and where they are, in an `also named` line (`also_named` with `json: true`) ([#44](https://github.com/Zozi96/spoor/issues/44)). A name written as `Type.method` is no longer dropped because the other names have nothing to do with it.
- `graph(mode="callers")` on a class, struct or other container includes the calls to its members.
- `graph(mode="callers")` closes the question in one reply ([#44](https://github.com/Zozi96/spoor/issues/44)): it says where the name is defined, prints each caller with the text of its call when all of them fit the **Budget** (one line per file otherwise), and ends a complete list with the same `text check` as `explore`. With `json: true` these are `defined_at`, `text` and `text_check`.
- In Claude Code, `read_code`, `workspace_changes`, `edit_code` and `index_manage` are loaded when first needed. The server-wide `alwaysLoad` that `spoor setup` writes had kept all seven tools in every session. With shorter instructions and rule, a session starts with about 2,300 tokens of spoor in its context instead of 3,500 (`/context` in Claude Code 2.1.358). Existing installs get the first part without a new `spoor setup`.
- A Claude Code session starts with about 600 fewer tokens of spoor in its context, 2,045 instead of 2,640 on Django ([#44](https://github.com/Zozi96/spoor/issues/44)); the part outside the tool definitions, which no prompt cache covers in a new session, goes from 1,064 to 469:
  - `spoor setup` no longer writes `~/.claude/rules/spoor.md`, which repeated the instructions of the MCP server. Running it again removes the one it wrote before. Other agents keep their rule.
  - The session-start note leaves out the file extensions, names 3 recent files instead of 5, and gives the path of the repository only when the session starts in another folder.
  - The description of the skill is half as long and keeps every case it is for.
- Agent guidance no longer asks for an absolute `path`: leave it out for the current project, or pass a relative one.

### Added

- `bench/explore_eval.py report` works out the amended Phase 1 gate of [ADR-0010](docs/adr/0010-beat-codegraph-strategy.md#amended-phase-1-gate-2026-12-27) ([#44](https://github.com/Zozi96/spoor/issues/44)), and `--set heldout` runs it on 20 tasks never used to tune spoor (`bench/explore_tasks_heldout.json`, with starting points drawn by `bench/explore_draw.py`). Once a run has been explained, its tasks move to `bench/explore_tasks_retired.json`, and new ones may not require the same files. A repetition that was cut short starts again in every arm, and the runs it replaces are kept.
- The Phase 1 gate compares arms with the geometric mean of the ratios per task, over at least 5 tasks per category, with the same limits ([ADR-0010](docs/adr/0010-beat-codegraph-strategy.md#second-amendment-the-statistic-not-the-limits-2026-12-28), [#44](https://github.com/Zozi96/spoor/issues/44)). A run that misses only the turns against `codegraph` is reported for the maintainer to decide.
- `bench/explore_eval.py run` keeps every arm in the same context ([#44](https://github.com/Zozi96/spoor/issues/44)): it refuses a temporary directory below an `AGENTS.md`, a `CLAUDE.md` or a `.claude` directory, no arm has web tools, the `codegraph` arm no longer runs Claude Code with `DO_NOT_TRACK` (which changes its system prompt and skills), and the run stops when a first request changes size or Claude Code offers an arm other built-in tools or skills. Traces keep the complete arguments of each call.
- `bench/explore_gates.py`: $0 checks of `explore` and `callers` on the four benchmark corpora and on symbols drawn at random from them, compared with an independent scan of the files.

### Fixed

- `graph(mode="explore")` finds a name asked for in one file or folder, such as `mail/smtp.py::Backend.send`, alone or with others. It used to ignore it or answer with unrelated **Definitions** ([#44](https://github.com/Zozi96/spoor/issues/44)).
- `graph(mode="explore")`, `impact` and `call_path` accept a `path` that names one file. `explore` takes it as a hint: when the target names **Definitions** that live elsewhere, it searches the whole **Index** and says so in a `note`.

## [0.3.4] - 2026-12-27

### Changed

- Builds with Blood **0.0.25** (pinned, up from 0.0.24): workflow checksums and `package.lock` moved to the official 0.0.25 release. Blood 0.0.25 is a targeted patch release with no new breaking changes, and no source changes were needed. No index-format change.
- Iteration 3b for [#44](https://github.com/Zozi96/spoor/issues/44): tuned default verbatim `graph(mode="explore")` (and CLI `--graph --verbatim`) **Budget** to 3,000 tokens (12,000 B; skeleton cap 2,400 B), raised `max_slots` from 6 to 10 (up to 6 primary focals at up to 85 lines / 3,400 B each so multi-symbol queries show every requested **Definition**), ranked callee slots by edge confidence, query-subtoken match, and substantive body span (`>= 12` lines, up to 4 callees with 2-hop `callee2` prioritized after the top 2 on single-def queries), unlocked up to 5 call-site-centered `caller` slots when a query has 0 callees (and up to 2 otherwise), expanded `cross_body_hits` / `ref_body_hits` to 5 with a per-file cap of 2 for cross-file diversity, and tightened MCP `read_code`'s schema wording to steer general reading toward `graph(mode="explore")` / `Read` and discourage `budget: 0` dumps on large files.
- Iteration 3 for [#44](https://github.com/Zozi96/spoor/issues/44): lowered default verbatim `graph(mode="explore")` (and CLI `--graph --verbatim`) **Budget** back from 4,000 to 2,500 tokens (10,000 B) with dynamic focal caps (140/90/60 lines; 35 lines for large containers with matched member methods), tighter neighbor caps (`path` 55, `method` 60, `body`/`ref` 55, `callee` 55, 1 `callee2` 65, 1 `caller`/`inherit` 45 only when total slots < 4), skeleton `min(25%, 2,200 B)` with `name_match` capped at 2 once >= 3 strong edges are shown, deferred `read_code` (removed `anthropic/alwaysLoad`), compacted MCP `initialize.instructions`, `graph.description`, and `RULE_MD`, and capped `SessionStart` context at 380 B without duplicating instructions.
- Raised default verbatim `graph(mode="explore")` (and CLI `--graph --verbatim`) **Budget** from 2,500 to 4,000 tokens (16,000 B) with 220-line / 9,000 B focal caps and 80-line / 3,600 B neighbor caps (`compact: true` stays at 1,000 tokens), removed the `; use read_code for more` nudge from omitted-lines notices, updated MCP instructions/`SKILL.md`/`RULE_MD` for `module::symbol` and parallel multi-symbol `explore` calls, and added compact per-call `call_log` instrumentation in `bench/explore_eval.py` ([#44](https://github.com/Zozi96/spoor/issues/44)).

### Added

- Hybrid trigram + **Code Graph** resolution in `explore` ([#44](https://github.com/Zozi96/spoor/issues/44)): `explore_body_intent`, `rank_body_candidate_files`, and `extract_explore_body_hits` reuse the daemon's in-RAM trigram **Index** (`base.bgi` + `LiveOverlay`, or `delta.bgi` on direct disk fallback) and `GlobalCache` for Tier-3 extra body terms, Tier-4 natural-language/debugging questions (preserving compound `-`/`_` tokens and matching both forms), and sparse-caller non-callable **Definitions** (`struct`/`type`/`const`/`var`/`enum`/`interface`/`field`) to promote exact enclosing methods (with `best_line` window centering and TS overload deduplication), top-level constant windows, and `body_refs` (compact/JSON) in <5 ms with zero SQLite or tree-sitter.
- Module-path-qualified **Definition** resolution (`module::symbol`, `pkg.mod.Type.method`) in `find_matching_defs` (matching crate/directory segments including `-`/`_` normalization and preferring direct file or entry-stem matches), plus Rust `#[cfg(test)]` / `#[cfg(all(..., test))]` / `#[test]` / `#![cfg(test)]` classification stored in existing flag bit 1 (`DEF_FLAG_TEST = 2`) in `graph.bgi` and `graph_delta.bgi` with zero binary format breakage ([#44](https://github.com/Zozi96/spoor/issues/44)).

### Fixed

- Fixed four `explore` call-log regressions ([#44](https://github.com/Zozi96/spoor/issues/44)): used `next_def_line_after` in `push_source_slot_window` so adjacent single-line constants/definitions (`end_line == 0`) are no longer dropped by false `sl + 15` range overlaps; demoted >20-definition unrelated homonyms without BFS and withheld plain-lowercase member-only tokens from becoming anchors when stronger identifier anchors exist; and trimmed/omitted `method_outline` in `render_explore` when budget is tight instead of dropping the entire source block.
- Fixed Tier-3 anchor-proximity ranking and homonym demotion in `explore` (demoting unrelated ambiguous homonyms like `Origin` when unambiguous anchors have no edge/dir/file-dep/4-hop path link), aggregated incoming `callers` from member methods on focal containers (skipping intra-container calls), and emitted `methods:` outlines on short structs whose methods sit outside the shown span ([#44](https://github.com/Zozi96/spoor/issues/44)).
- Fixed `bench/explore_eval.py` `one_run` omitting `call_log` when saving parsed `stream-json` traces, with `run_writer` self-tests ([#44](https://github.com/Zozi96/spoor/issues/44)).
- Improved `explore`, `callers`, and `impact` signal hygiene ([#44](https://github.com/Zozi96/spoor/issues/44)): aggregated outgoing `callees` from member methods on focal classes/structs, added compact `methods:` outlines and query-term member promotion for truncated containers (tracking shown line ranges rather than full container spans), deduplicated `callees`/`callers` by symbol `(file_id, enclosing, name)` (collapsing overloaded definitions while preferring wider bodies) with `(×N)` call-site counts, restricted auto `call_path` and verbatim neighbor slots to strong **Edge Confidence** edges (`import_resolved` / `scope_resolved`, falling back to `name_match` only up to 2 hops), added up to 2 strong 2-hop `callee2` slots ranked by 1-hop callee order on narrow queries, and tagged/separated Rust `#[cfg(test)]` callers into `[test]` / `affected_tests` so test helpers never pollute production `impacted_defs` or verbatim source slots.

## [0.3.3] - 2026-12-26

### Changed

- Builds with Blood **0.0.24** (pinned, up from 0.0.23): workflow checksums and `package.lock` moved to the official 0.0.24 release, and the source gained three small fixes for 0.0.24's stricter ownership checker (`.clone()` where a borrowed view is kept) and the new `std.sys.IoKind` variant `NotPermitted`. No index-format change.
- Slimmed MCP `tools/list` schemas, `initialize.instructions`, and `RULE_MD`, removing rarely used internal/debug flags from the advertised tool schemas while keeping full runtime compatibility in `spoor mcp`: `tools/list` dropped from 10,433 B (~2,608 tok) to 6,819 B (~1,704 tok; compact envelope 6,345 B), `initialize.instructions` from 637 B (~159 tok) to 324 B (~81 tok), and `RULE_MD` from 2,173 B (~543 tok) to 584 B (~146 tok) — total always-loaded overhead dropped from 13,243 B (~3,310 tok) to 7,727 B (~1,931 tok, −41.7%).
- Updated `initialize.instructions`, `RULE_MD`, and `skills/spoor/SKILL.md` so agents keep the default **Index** and **Budget** active on their first search instead of passing `no_ignore` / `include_noise` preemptively (both force a full **Scan**).
- Updated `initialize.instructions`, `SessionStart`, `RULE_MD`, and MCP `graph`/`read_code` descriptions to guide agents to start symbol/caller/callee/call-path/impact questions with `graph`, batch independent calls in parallel, use `Read` for full files/large sections, and reserve `read_code` for surgical reads in very large files.
- Routed MCP `graph(mode="def"|"callers"|"callees")` (and opt-in `--graph` on CLI `def`/`callers`/`callees`) plus daemon `OP_DEFINE` **Nomination** through the daemon's in-RAM `GraphSnapshot`, removed the redundant `OP_PING` before `OP_GRAPH` via `try_graph_autostart`, deduplicated `(other_def, line)` edges keeping the strongest **Edge Confidence**, and compacted `def`/`callers`/`callees` output while keeping live `OP_DEFINE`/`OP_REFS` fallbacks for `scan=true`, `--no-ignore`, `--hidden`, `--fresh`, **Session** memory, pagination, `outline`, and missing **Definitions** ([#45](https://github.com/Zozi96/spoor/issues/45)). Across `django`, `hugo`, `typeorm`, and `ruff` (warm buffered stdio MCP median, 16/16 hits), `def` dropped from 3.93–39.46 ms (108–117 tok) to 1.20–1.45 ms (24–31 tok), `callers` from 4.95–12.57 ms (288–719 tok) to 1.05–1.37 ms (59–169 tok), `explore` from 1.40–1.77 ms to 1.05–1.46 ms, and `callees` ran in 0.99–1.12 ms.
- Separated `affected_tests` from `impacted_files` in `graph` `impact` (with a dedicated ~30% test budget and ~35% production-file share of the remaining budget so large **Definition** lists do not starve either section), and exempted `route` **Definitions** from `dead` code reporting ([#46](https://github.com/Zozi96/spoor/issues/46)).
- Updated MCP `initialize.instructions`, `graph` tool schema (`compact`, `session`, `seen`), `RULE_MD`, and `skills/spoor/SKILL.md` so agents call `graph(mode="explore")` directly without re-opening shown verbatim lines via `Read` ([#44](https://github.com/Zozi96/spoor/issues/44)).

### Added

- Zero-`ToolSearch` MCP bootstrap ([#44](https://github.com/Zozi96/spoor/issues/44)): emitted `_meta: { "anthropic/alwaysLoad": true }` on `search_code`, `find_files`, `read_code`, and `graph` in `tools/list`, added `"alwaysLoad": true` to the root Claude plugin `.mcp.json`, and updated `spoor setup --agent claude` to emit `"alwaysLoad": true` in `.mcp.json` / `.claude.json` while keeping non-Claude agent configs unchanged.
- One-shot surgical verbatim `explore` with automatic **Session** **In Context** deduplication ([#44](https://github.com/Zozi96/spoor/issues/44)): `graph(mode="explore")` (and CLI `spoor explore --graph --verbatim` / `--compact`) now resolves single symbols (`Name`, `Type.method`, `mod::fn`), file paths, multi-symbol queries (automatically computing connecting `call_path`s including class-member expansion), and natural-language questions, returning `<n>\t<line>` on-disk source from daemon `GlobalCache` within a 2,500-token (10,000 B) default **Budget** (`compact: true` keeps metadata only at 1,000 tokens). Extended `OP_GRAPH` with trailing-byte-compatible `compact`, `verbatim`, `session`, and `seen` fields so repeated calls and follow-up `read_code` / `search_code` calls share identical `(line_no, line_hash)` **Session** **Memory** and collapse proven-unchanged blocks to `[in context: path:Lstart-Lend, unchanged]` stubs.
- Windows x64 (**beta**) support on Blood `0.0.24`: restored blocking CI (`.github/workflows/windows.yml`), added `windows-x86_64-beta` zip packaging and checksum verification to `.github/workflows/release.yml`, and documented PowerShell installation and beta limits ([#39](https://github.com/Zozi96/spoor/issues/39)).
- Qualified symbol lookup (`Type.method` and `mod::fn`) in `def`, `refs`, `callers`, and `callees` (matching `graph`'s `explore`, `impact`, and `call_path` modes) without changing the daemon RPC protocol.
- Pure-Blood **Code Graph** semantic depth ([#46](https://github.com/Zozi96/spoor/issues/46)): import alias tracking and JS/TS default import resolution, 1–2 hop barrel re-export resolution (including renamed re-exports via `BarrelIndex.export_names`, `graph_delta.bgi` v2, and live watcher importer refresh in `RepoState.refresh_barrel_importers`), local receiver-type inference and multi-line chained constructor calls (`new Type(...)\n.method()`), method override links plus bounded upward/downward polymorphic dispatch, and route extractors for Django, FastAPI/Flask, Express/Fastify/Hono + Next.js App Router, Go Gin/Echo/Chi/`net/http`, Rust Axum/Actix-web, Java Spring, Ruby Rails, and PHP Laravel.
- Promoted Dart, Scala, Elixir, Zig, and Vue/Svelte/Astro SFCs (`<script>` blocks and Astro `---` frontmatter) to Tier 1 across **Definitions**, **References**, **Code Graph** extraction, and `dangling` language families ([#46](https://github.com/Zozi96/spoor/issues/46)). Across `django`, `hugo`, `typeorm`, and `ruff`, cold builds stayed at 205.9–824.0 ms (`django`: 562.4 ms, 12.18 MB), warm buffered stdio MCP medians stayed at 1.10–1.50 ms (`def`/`callers`/`explore`, 16/16 hits), `typeorm` `EntityManager.save -> EntityPersistExecutor.execute` resolved at 1 hop (`import_resolved`), and `affected_tests` showed zero overlap with `impacted_files`.

### Fixed

- Suppressed cross-language `name_match` call and inheritance edges via coarse language families (`ruff` `check_path` now has 0 `.py` callees, down from false matches into `ctypeslib.py`), prevented TypeScript method overload signatures from swallowing implementation headers (and preferred body-containing **Definitions** in `named_caller`), and excluded bare `test.py` from `is_test_path` so production files such as `django/core/management/commands/test.py` are not classified as tests ([#46](https://github.com/Zozi96/spoor/issues/46)).
- Fixed unbuffered `bufsize=0` pipe reads in `bench/bench_rivals.py` (`StdioJsonRpc` and `LspClient`) to use buffered `bufsize=-1`, removing artificial per-byte syscall latency across all benchmarked MCP/LSP servers ([#45](https://github.com/Zozi96/spoor/issues/45)).
- Fixed Windows path-separator and root handling across parent-index discovery (`find_index_root`), parallel directory walking (`ancestor_rel_base`, `join_fs_path`, `trim_root_slash`, `parent_dir_str`), daemon `OP_READ_FILE` containment checks (`is_inside_root`), `apply_refresh` / `event_rel`, hook/edit/search path helpers, and `spoor uninstall` (`\` separators, `spoor.exe` discovery, and resolved separator matching), plus Windows test-suite compatibility (JSON-escaped paths, symlink capability probe, POSIX-only guards).
- Excluded dotfiles and agent configuration paths (such as `.mcp.json` and `.claude/...`) from the `recent:` list in the `SessionStart` hot map.
- `spoor setup --agent claude --scope project --allow-tools` and `spoor doctor --agent claude --scope project` now remind users that project-scoped `permissions.allow` applies only after Claude Code trusts the workspace, and that headless `claude -p` needs `--allowedTools` or user scope.
- MCP `graph(mode="def", outline=true)` now accepts a file path in `target` (either standalone or relative to a directory `path`, rejecting paths outside `path`) instead of failing when agents pass the file in `target`; passing a symbol name alongside a file `path` still returns an error.

## [0.3.2] - 2026-12-26

### Changed

- `spoor changes --mode dangling` reads the files itself instead of asking the daemon for them one at a time. On Django, looking for `mark_safe` (263 results) took 74 ms instead of 2.0 s.
- `spoor def`, `refs`, `callers`, `callees`, and `explore` execute in parallel inside the daemon against cached file bytes (`OP_DEFINE` / `OP_REFS`) instead of fetching candidate files one RPC at a time, keeping **Session** memory and live freshness intact ([#30](https://github.com/Zozi96/spoor/issues/30)). On Django 6.0 (warm median of 15 runs), `def QuerySet .` dropped from 315.4 ms (v0.3.1) to 16.0 ms (23.3 ms `--no-daemon`), `def mark_safe .` from 81.0 ms to 12.2 ms (13.7 ms `--no-daemon`), `refs QuerySet .` from 134.6 ms to 28.3 ms (31.6 ms `--no-daemon`), and `explore QuerySet .` from 126.9 ms to 25.4 ms (27.9 ms `--no-daemon`), with identical output.

### Fixed

- `spoor changes --mode dangling` and `workspace_changes` find what still uses a renamed or removed **Definition** without being given its name ([#25](https://github.com/Zozi96/spoor/issues/25)). Before, they only knew of deleted files. Names that are still defined somewhere else, or as common as `get`, are left out, and the note says so. `--deleted` and `--removed-def` still answer only what they are asked.
- What a file defined before it changed is kept when the **Index** is built again, so `--mode symbols` and `--mode dangling` no longer forget earlier changes.
- `spoor changes --mode dangling` indexes deleted filenames and removed **Definitions** instead of checking every line against every deleted file name, parses imports structurally to skip qualified imports naming another module (such as `from django.db import models`), and reports each matching line once even when multiple deleted files share a basename ([#31](https://github.com/Zozi96/spoor/issues/31)). On Django 6.0, deleting `django/contrib/gis/geos` + `django/contrib/gis/db` dropped from 38.73 s / 4,190 lines (v0.3.1) to 1.30 s / 1,047 lines, and deleting all of `django/contrib/gis` dropped from 158.25 s / 1,587,284 lines to 1.86 s / 3,385 lines.

## [0.3.1] - 2026-12-26

### Changed

- spoor is built with Blood **0.0.23** (was 0.0.22). Building from source needs that version, and Blood now keeps its build cache in `~/.cache/blood` instead of `.blood/` in the repository. Results and the **Index** format are the same, so no rebuild is needed.

### Fixed

- `spoor --help` lists `spoor index --local` and `spoor setup --allow-tools`.

## [0.3.0] - 2026-12-25

Design and measurements: [ADR-0006](docs/adr/0006-v03-architecture-and-roadmap.md) and [BENCHMARKS.md](BENCHMARKS.md).

### Added

- **Wave 1 — `#1` scan engine, file discovery, filters, Surgical Read, and compact JSON `v2`:**
  - Default **Index** storage moved to the platform user cache (`~/.cache/spoor/indexes/<repo-hash>/` on Linux, configurable via `SPOOR_CACHE_DIR` / `XDG_CACHE_HOME`), with `--local` opt-in for `<repo>/.spoor/` and automatic detection of existing `<repo>/.spoor/`.
  - Upgraded binary **Index** format from `BGIDX001` to **`BGIDX002`** (`BGDEL002` overlay) with `--hidden` coverage metadata and daemon-served `mtime_ns`; older `BGIDX001` indexes rebuild cleanly with an explicit notice.
  - Parallel walk+search pipeline (`--scan`), parallel `spoor status`, hoisted AVX2/Teddy multi-literal SIMD prefiltering (`std.simd.u8x32`), zero-extra-`stat` daemon ranking, and daemon `GlobalCache` RAM reads for symbols and reads.
  - Zero-walk filename/path finder (`spoor files` / MCP `find_files`, `spoor.files/v1`) served from daemon RAM (`path_to_id`) with parallel walk fallback.
  - **Surgical Read** (`spoor read` / MCP `read_code`, `spoor.read/v1`) for **Definition** bodies, `<path>#L<line>` ±N windows, enclosing **Definitions**, and file outlines with FNV-1a `content_hash` and **Session** memory deduplication.
  - Pure-Blood path filters (`-g`/`--glob`, `-t`/`--type`, `-T`/`--type-not` with 30 canonical types and aliases), **Budget**-bounded context lines (`-A`/`-B`/`-C` with honest match counts), multiline search (`-U`/`--multiline`), and boolean/proximity **Query** expressions (`--and`, `--not`, `--near`, `--expr`).
  - Compact JSON contract **`spoor.search/v2`** as the MCP and `--json` default (grouping matches per file with `l`/`t`, dropping redundant `<path>#L<line>` `id` handles, trimming default small-needle metadata), while preserving `spoor.search/v1` via `--schema v1` / MCP `schema: "v1"`.
  - Unified **Session** memory (`Memory`) across `search_code`, `read_code`, and `graph`.
- **Wave 2 — Live workspace changes, deletions, and upgraded 6-agent hooks:**
  - Daemon **Journal** now records **added, modified, and deleted** paths alongside symbol signature snapshots.
  - **Session** memory emits `deleted_since_sent` notifications alongside `changed_since_sent` across `search_code` and `read_code`.
  - Added `spoor changes` / MCP `workspace_changes` (`spoor.changes/v1`) supporting `files` (added/modified/deleted) and `dangling` (**Dangling References** to deleted files or removed/renamed **Definitions**, skipping comments and strings).
  - Upgraded all 6 native agent hooks (Claude Code, Antigravity, Codex, OpenCode, Grok Build, Hermes Agent): lowered unindexed activation threshold from 2,000 to **500** examinable files (indexed repos stay active at any size), added `Glob`/`find`/`fd` → `find_files` redirection, captured `Grep`/`rg` calls with `-g`/`-t`/`-A/-B/-C`/`-U`, added strictly advisory deletion and signature **Dangling Reference** warnings, and kept `SessionStart` strictly non-mutating (zero silent auto-indexing).
- **Wave 3 — Persistent zero-token Code Graph (`BGGPH001`) and 15 Tier-1 languages:**
  - Promoted **Java** to Tier 1 alongside the 14 existing Tier-1 languages (Python, Go, Rust, Ruby, PHP, JS/TS, Kotlin, Swift, Blood, PowerShell, Shell, C#, C, C++ — **15 Tier-1 languages** total plus Tier 2 generic coverage).
  - Single-pass binary **Code Graph** sidecar (`BGGPH001` `graph.bgi` + `BGGDL001` `graph_delta.bgi`, bound to `base.header_hash`), extracted alongside `base.bgi` with **0 LLM tokens** and zero external AST/LSP dependencies, maintained live by `GraphOverlay`.
  - Explicit **Edge Confidence** tags (`import_resolved`, `scope_resolved`, `name_match`) on every edge.
  - Deterministic graph CLI subcommands and MCP `graph` modes (`spoor.graph/v1`): `explore --graph`, `impact` (N-hop and `--changed`), `path` (`call_path` BFS), `deps` (`importers`, `dependencies`, iterative Tarjan SCC `cycles`), `dead` (`dead_code` with dynamic-dispatch/entrypoint caveats), `arch` (**Architecture Map** PageRank hubs + communities), and `changes --mode symbols`.
- **Wave 4 — Structured Edits, 7-tool MCP consolidation, and 4-axis benchmark suite:**
  - **Structured Edits** (`edit_code` / `spoor rename|replace|edit`) with tiered safety: multi-file `rename_symbol` and `batch_replace` default to `dry_run=true` (**Edit Plan** unified diff) and require confirmation + optimistic `Ident` + atomic multi-file rollback; single-file `edit_symbol` and `insert_after_symbol` require `expected_hash`; all applied edits refresh `delta.bgi`, `graph_delta.bgi`, `GlobalCache`, and `Memory` synchronously and emit post-edit **Dangling Reference** checks. *(Final integration note: benchmarked post-merge via `bench/bench_v03.py` — see "v0.3.0 benchmarks (post-merge verification, 2026-12-24)" in [BENCHMARKS.md](BENCHMARKS.md): 15/15 MCP eval tasks passed, 7 tools, −51.3% schema overhead; one post-merge defect found by the corpus benchmarks, tracked in issue #12.)*
  - Consolidated MCP server surface back to **7 polymorphic tools** (`search_code`, `find_files`, `read_code`, `graph`, `workspace_changes`, `edit_code`, `index_manage`) while keeping granular CLI subcommands and `v1` schema compatibility.
  - Added deterministic, zero-LLM-token 4-axis benchmark suite [`bench/bench_v03.py`](bench/bench_v03.py) covering search/scan/`find_files`/JSON `v2` vs `v1`, **Code Graph** build/footprint/latency + 7-mutation incremental consistency, **Structured Edits** & deletion safety, and a 15-task MCP eval with `tools/list` schema token accounting.

_Also included in `0.3.0` (carried forward from pre-release `[Unreleased]`):_

- Tier-1 symbol support for **PowerShell** (`.ps1`/`.psm1`/`.psd1` were not
  mapped at all before): `function`/`filter`/`workflow` definitions including
  scope prefixes (`script:`, `global:`, …) and `Verb-Noun` names, plus `class`
  and `enum` types. Comments (`#` and `<# #>`) and here-strings are handled.
- Tier-1 symbol support for **Shell**: functions defined as `name() {`,
  `function name {` or `function name() {`, including a brace on the following
  line (previously missed entirely).
- Tier-1 symbol support for **C#**: classes, structs, interfaces, enums and
  records with any modifier run, plus methods and constructors attributed to
  their containing type.
- Tier-1 symbol support for **C** and **C++** (one shared C-family scanner):
  structs/unions/enums with bodies, typedefs (including anonymous and
  function-pointer ones) and functions with the brace on the same or the next
  line; C++ adds namespaces, templates, out-of-line methods, `using` aliases
  and export macros between keyword and name (`class LLVM_ABI Module`).

- **`spoor setup --agent claude --allow-tools`** allows the five read-only MCP tools in Claude Code; `--remove` takes the rules away. `Read(...)` deny rules do not apply to MCP tools, so it is opt-in.
- **`spoor hook --agent cursor`** and `hooks/cursor-hooks.json`, in the hook format of the Grok Build desktop app.
- `spoor setup` and `spoor doctor` print the steps that only you can take (allow rules in Claude Code, `/hooks` in Codex, project plugins in Hermes) and notice when the spoor plugin is enabled, so that nothing is installed twice.

### Changed

- **Cold index build 3–22× faster than 0.3.0 (#13)**, with byte-identical indexes: Laravel 1,880 → 86 ms, Django 2,250 → 126 ms, synth51k 1,010 → 300 ms. Edges are resolved on numbered names, on all cores and alongside the shard encoding; a file numbers its names and a worker its files, so that each mention of one takes 4 bytes at most; an open file is asked if it is unchanged instead of its path; `base.bgi` is written while the graph is still being resolved. Against 0.2.0, which has no **Code Graph** and leaves out hidden files, all three are within the +15% guardrail: Laravel +13%, Django −26%, synth51k −32%.
- **`search -l` on broad queries through the daemon (#14):** the paths of an answer are built with less work per file, 4–6% faster over 51,006 files. Interleaved against 0.2.0, queries that return 2,300 files or more are 2–7% faster.

- Definition names may contain an internal hyphen, so `spoor def Append-Path`
  and `refs` work for PowerShell and Shell commands. In those two languages
  the hyphen joins name parts (`Path` does not match inside `Append-Path`);
  in code, member access and variables still end a hyphenated name.

### Fixed

- **Capped indexed `search -l` stops reading soon after its page is full (#18):** plain `-l` with a file cap stops reading soon after its page is full, making broad queries much faster and keeping the daemon cache small.
- **Redirected searches find what the original would:** `grep 'a\|b'` and other basic patterns are translated, dotfiles are included when the original reads them, and the message says when ignored or generated files are left out. Searches without an equivalent run as they are: ignored or generated folders, `find` and `fd` calls that also list folders, `find -path`, `rg --replace`, and several commands on separate lines.
- **Claude Code:** a search is redirected only once spoor may run without asking. Before, `grep`, which needs no approval, became a call that did. Setup and doctor follow `CLAUDE_CONFIG_DIR`.
- **Codex:** the plugin's hooks and MCP server load, and `apply_patch` edits are read from the key Codex sends.
- **OpenCode:** the plugin works in V1, which refused it, and in V2, where it registered no hooks. It is now one file, `plugins/spoor.js`, that needs no config entry. Setup removes the old folder and entry.
- **Hermes Agent:** a redirect blocks the call (`message`, not `reason`), notes reach the model through the tool's result, and the plugin reads `TERMINAL_CWD` and `file_glob`.
- **Grok Build:** `run_terminal_command` and `search_replace` are recognized, and the desktop app gets hooks in its own format, once.
- **File types** match ripgrep's more closely (`js` includes `.vue`, `shell` includes `.bashrc`, `java` includes `.properties`, and others).
- Documentation that still named the four MCP tools of 0.2.0 or the 2,000-file threshold, and the default `--json` schema on the CLI (`v1`).
- **Index crash on C#, C++ and PowerShell corpora (#12):** a type name not followed by `<` sent the generics scanner below zero (`integer_overflow` in `past_angles_in`). Aspnetcore, PowerShell, Blood, Linux and LLVM now index. A `typedef` whose body is longer than 20 KB no longer hangs the build.
- **A root spelled in another letter case finds its index on macOS and Windows:** the user cache keyed its folder on the resolved root's exact spelling, so a root indexed as `sub` was not found as `SUB`. Where the filesystem folds case, the cache folder is now keyed on the folded root, so every spelling of one root shares its index.
- **Benchmark harnesses against v0.3.0 (#15):** `bench/bench_v020.py` measures the index wherever the binary keeps it (`<repo>/.spoor/` or the user cache), fails if there is none, gives each binary its own corpus copy, cache and daemon, and labels results with the versions measured. `bench/agent_eval.py` asks its questions through the consolidated `graph` tool (6/6), or through the older tools on older binaries.

### Security

- **Hook notes no longer approve the call they are about:** a **Dangling Reference** or fan-out note answered `permissionDecision: "allow"`, which made Claude Code run that `rm` or edit without its permission prompt. Notes now carry no decision in any agent ([ADR-0007](docs/adr/0007-hooks-that-do-not-decide.md)).

## [0.2.0] - 2026-12-24

Design and measurements: [ADR-0005](docs/adr/0005-agent-output-contract-and-ranking.md) and [BENCHMARKS.md](BENCHMARKS.md).

### Added

- **Versioned JSON contract `spoor.search/v1`:** every match has a stable `id` (`<path>#L<line>`), and whatever a page leaves out is counted.
- **Ranked results:** definitions first, then other code, then tests, with vendored and generated files last. The order is the same through the daemon, `--no-daemon` and `--scan`. Choose it with `--order ranked|walk|recent`.
- **Stateless cursors:** `--cursor` continues a ranked result, and the page says so if files changed in between.
- **Rollups:** match counts by folder, extension and top files when a page leaves out most of a broad result. Groups come with a cursor that opens just that group. Control them with `--overview` / `--no-overview`.
- **Zero-result diagnostics:** an empty search reports the files it skipped (ignored, hidden, noise, binary, unreadable, outside the path) and the state of the index.
- **Near-miss suggestions:** up to 5 names that differ in case, word style or a typo, each looked up and given with its real match and file counts.
- **Batches:** `--also PATTERN` (MCP `also`) runs up to 10 searches in one call with one shared token budget and one deadline (`--timeout` on the CLI). Lines already shown by an earlier query are only referred to.
- **Working-set filters:** `--modified-since` and `--changed-this-session` limit a search to recently changed files and count what they leave out.
- **Telemetry:** `freshness` and `usage` in JSON report the index state, tokens, search and explanation time, and files ruled out by the index. `--stats` prints the cost on stderr for plain text, and `spoor status` shows the index generation.
- **Session memory:** the daemon remembers which lines an MCP session was sent and returns those proven unchanged as references, spending the saved budget on new lines. Anything not proven unchanged is sent again. Control it with `seen` (`refs`, `delta`, `full`), `session`, `SPOOR_SEEN` and `SPOOR_SESSION`; the CLI takes part only with `--json` and a named session.
- **Definitions at query time:** `spoor def NAME`, `spoor def --outline FILE` and the MCP tool `find_symbol`, with the JSON contract `spoor.symbols/v1`. Matches from generic language patterns are marked low confidence.
- **References, callers and callees:** `spoor refs`, `spoor callers`, `spoor callees` and the MCP tool `find_references`, with the JSON contract `spoor.refs/v1`. Matching is by name, without type resolution, and every result discloses how many definitions share the name.
- **Symbol exploration:** `spoor explore NAME` and the MCP tool `explore` combine definitions, callees, callers and key references in one call with a default budget of 1,000 tokens (`spoor.explore/v1`).
- **Hot map at session start:** in indexed repos, the `SessionStart` hook adds a summary of the main folders, file types and recently modified files, in under 250 tokens.
- **Pre-edit fan-out warning:** the `PreToolUse` hook warns when an edit changes the signature of a production definition that is referenced in 15 or more other files. It is advisory and never blocks the edit.
- **Session reset from hooks:** when an agent compacts or clears its context, the `SessionStart` hook makes the daemon forget what that session was sent, falling back to the repo and then to all sessions.

### Changed

- `--json` and MCP `search_code` now return ranked pages by default. Plain CLI text on stdout keeps its previous order and format unless `--order`, `--cursor` or `--overview` asks for pages.
- With `--json --files-only`, `matches` is now empty; it used to hold lines that the option promises to leave out.
- Plain `-l` output has a faster path.

### Fixed

- The bundled agent skill now gives `--` as the way to search for a pattern with a leading dash, and no longer makes outdated claims about subfolder searches, index freshness and the 2,000-file threshold.

## [0.1.0] - 2026-12-24

First release under the name **spoor**. Versioning restarts here, and the releases and tags made under the former name were removed. See [ADR-0004](docs/adr/0004-rename-to-spoor.md).

### Added

- Automatic index migration: on first use, an existing index directory under the former name is renamed to `<repo>/.spoor/` in place. The index format is unchanged, so no rebuild is needed.

### Changed

- **Breaking:** renamed the tool to **spoor** everywhere: repository, binary and CLI, Blood package, MCP server, plugins, skills, hooks, agent integrations and docs site. Old GitHub URLs redirect.
- **Breaking:** environment variables now use the `SPOOR_*` prefix, with no aliases for the former prefix.
- **Breaking:** the daemon runtime directory and recorded integration state are not migrated. Run `spoor setup` once after upgrading, and `spoor doctor` to verify.

### Fixed

- Subdirectory searches support `--fresh` together with `--no-daemon`.
- Daemon hardened against denial-of-service inputs, and the Hermes integration flow YAML corrected. (Both from the final pre-rename pull request, as listed in the GitHub release notes.)

[Unreleased]: https://github.com/Zozi96/spoor/compare/v0.11.4...HEAD
[0.11.4]: https://github.com/Zozi96/spoor/compare/v0.11.3...v0.11.4
[0.11.3]: https://github.com/Zozi96/spoor/compare/v0.11.2...v0.11.3
[0.11.2]: https://github.com/Zozi96/spoor/compare/v0.11.1...v0.11.2
[0.11.1]: https://github.com/Zozi96/spoor/compare/v0.11.0...v0.11.1
[0.11.0]: https://github.com/Zozi96/spoor/compare/v0.10.0...v0.11.0
[0.10.0]: https://github.com/Zozi96/spoor/compare/v0.9.0...v0.10.0
[0.9.0]: https://github.com/Zozi96/spoor/compare/v0.8.0...v0.9.0
[0.8.0]: https://github.com/Zozi96/spoor/compare/v0.7.0...v0.8.0
[0.7.0]: https://github.com/Zozi96/spoor/compare/v0.6.1...v0.7.0
[0.6.1]: https://github.com/Zozi96/spoor/compare/v0.6.0...v0.6.1
[0.6.0]: https://github.com/Zozi96/spoor/compare/v0.5.2...v0.6.0
[0.5.2]: https://github.com/Zozi96/spoor/compare/v0.5.1...v0.5.2
[0.5.1]: https://github.com/Zozi96/spoor/compare/v0.5.0...v0.5.1
[0.5.0]: https://github.com/Zozi96/spoor/compare/v0.4.0...v0.5.0
[0.4.0]: https://github.com/Zozi96/spoor/compare/v0.3.4...v0.4.0
[0.3.4]: https://github.com/Zozi96/spoor/compare/v0.3.3...v0.3.4
[0.3.3]: https://github.com/Zozi96/spoor/compare/v0.3.2...v0.3.3
[0.3.2]: https://github.com/Zozi96/spoor/compare/v0.3.1...v0.3.2
[0.3.1]: https://github.com/Zozi96/spoor/compare/v0.3.0...v0.3.1
[0.3.0]: https://github.com/Zozi96/spoor/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/Zozi96/spoor/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/Zozi96/spoor/releases/tag/v0.1.0
