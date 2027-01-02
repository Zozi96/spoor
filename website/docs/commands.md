---
description: "Every spoor command and flag: search, files, read, symbols, the code graph, edits, index, daemon, setup and MCP, with defaults and exit codes."
sidebar_position: 4
---

# Commands

A `[path]` left out means the current folder. `spoor --help` prints the full
list of options for each command.

## Index

```text
spoor index [build] [path] [--rebuild] [--no-daemon] [--local]
    build or update the index and the code graph (watches by default)
spoor index status [path] [--json]
    detailed index and code graph inspection (spoor.index/v1)
spoor index watch [path] [--local] [--json]
    ensure the index exists and pin it in the daemon for live updates
spoor index unwatch [path] [--json]
    flush, unpin, and disable automatic background watching
spoor index drop [path] [--dry-run] [--json]
    detach from the daemon and delete the index
spoor status [path] [--json]
    unified index, code graph, daemon and changes overview (spoor.status/v1)
```

The index goes to `<repo>/.spoor/` by default, with its own self-ignoring
`.gitignore` (`*`) so git leaves it alone. Watch mode is **active by default**:
indexed repos stay pinned in the daemon without idle eviction, persisting
edits to `delta.bgi`/`graph_delta.bgi` and compacting `base.bgi` in the
background (run `spoor index unwatch` to opt out via `<idx_dir>/nowatch`, or
`spoor index watch` to re-enable — it reconciles after attach so edits during
index build are not missed). Pinned watched repos are recorded in `watched.tsv`
in the daemon runtime directory and restored asynchronously on daemon startup
(pruning missing or unwatched entries). `SPOOR_MAX_WATCHED_REPOS` (default `16`,
`0` = unlimited) caps pinned repos by LRU-evicting the oldest without writing
`nowatch` or removing it from `watched.tsv`. An index already in your user cache
is kept and used without re-indexing. `SPOOR_CACHE_DIR` overrides the location
to the user cache, and a repository where the local directory cannot be
created or written falls back there automatically. `--local` explicitly
selects `<repo>/.spoor/`.

## Search and read

```text
spoor search <pattern> [path] [options]
    search file contents, through the index if there is one
    (-e/--pattern for dash-prefixed patterns; -c/--count for counts;
     global flags work before or after the command; --flag=value accepted)
spoor files [query] [-d PATH] [-g GLOB] [-t TYPE] [-T TYPE]
            [--hidden] [--json]
    find files by name, path or glob
spoor read <file[#Lline|:start-end]> [symbol]
           [--symbol NAME | --enclosing | --outline] [-C N] [--json]
    one definition, some lines or an outline, with a hash of what was read
spoor changes [files|symbols|dangling] [path] [--base REF] [--since DURATION|ISO|MS]
              [--deleted FILE] [--removed-def NAME] [--json]
    what changed under the daemon's watch (or vs the merge base of REF and HEAD), and what broke with it
```

`changes dangling` needs no names. It looks for uses of every file that
was deleted and every definition that was renamed or removed since the daemon
began to watch the repository. The note at the end of the answer says which
names it left out, because they are still defined somewhere else or are as
common as `get`. It goes by name and not by type, so read the lines before you
change them. Pass one with `--removed-def` to look for it anyway. With
`--deleted` or `--removed-def` the answer covers what you name.

The daemon only knows what changed under its watch. Answers as text say since
when (`complete since 2027-01-02T09:30:00Z`). If the branch already had commits
of its own by then, they also say so and advise `--base` with the default
branch of the repository.

`--base REF` asks git instead. It compares the merge base of `REF` and `HEAD`
with the files on disk, so it covers the commits of the branch and everything
staged, unstaged and untracked, and nothing that is newer on `REF`. The answer
begins with `compared with REF (merge base <short>) and the files on disk`.

- It does not go with `--since`, `--deleted` or `--removed-def`.
- `symbols`, `dangling` and `impact` compare up to 2,000 changed files and
  64 MiB of old contents. Above that they stop and say so; `files` still lists
  everything.
- `dangling <folder>` lists uses in that folder, also of what another folder
  lost.
- What could not be compared is named or counted in the note, for example files
  whose old contents a partial clone does not have.

## Symbols and the code graph

```text
spoor def <name> [path]
    where a name is defined (auto Code Graph)
spoor refs <name> [path]
    classified references grouped by scope
spoor explore <name|-> [path] [--compact] [--no-graph] [--session NAME]
    verbatim on-disk code + graph (3,000 tok default; --compact for metadata); pass a stack trace (or `-` to read it from stdin) to show the failing frames innermost first, with or without an index, and questions in words use two-stage BM25 and list missing/weak terms
spoor graph callers|callees <name> [path]
    callers and body callees (auto Code Graph, lexical fallback)
spoor graph impact <target|--changed> [path] [--base REF] [--hops N]
    what a change to a file or a symbol can reach (with `--changed --base REF`, compares merge base vs disk and appends references to removed definitions/files); affected tests are ranked by symbol-name, path, and optional git co-change history evidence with test support grouped last, impacted files break within-hop ties by history, and up to 5 non-linked files appear under `often changed together, no code link:`
spoor graph path <from> <to> [path] [--max-depth N]
    the shortest chain of calls between two symbols
spoor graph deps [all|importers|dependencies|cycles] [file] [-d PATH]
    who imports a file, what it imports, and import cycles
spoor graph dead [path] [--scope PREFIX]
    definitions that nothing refers to: no call, and no other text with their name
spoor graph arch [path] [--top N]
    the central symbols and groups of modules
```

The `graph` commands (other than `callers`/`callees` lexical fallback) and
default `explore` query the persistent Code Graph when an index exists.

`<name>` can be `save`, `Type.save` or `mod::save`. When several files define it,
ask for one with its path: `mail/smtp.py::save`, or `mail/::save` for a folder.
The path narrows the definitions. `refs`, and `graph callers` without an index,
find references by name alone, so they still list every use.

## Edits

```text
spoor edit symbol <file> <symbol> --expected-hash H
                  [--body CODE | --body-file FILE] [--dry-run] [--json]
spoor edit insert <file> <symbol> --expected-hash H
                  [--body CODE | --body-file FILE] [--dry-run] [--json]
spoor edit rename <old> <new> [path] [-g GLOB] [-t TYPE]
                  [--include-strings] [--include-comments] [--apply]
spoor edit replace <pattern> <replacement> [path]
                   [-F] [-g GLOB] [-t TYPE] [--apply]
```

`edit rename` and `edit replace` show a diff and write nothing until you pass
`--apply`. `edit symbol` and `edit insert` write at once, but only if the hash
that `spoor read` gave you still matches the file. In a language recognized with
low confidence they refuse a definition whose end they cannot tell, such as a
Lua function closed by `end`.

## Daemon, agents and MCP

```text
spoor daemon start [--cache-mb N] | stop | status [--json]
spoor setup [install|remove] [path] [--agent LIST|all] [--scope user|project]
            [-d PATH] [--allow-tools] [--prompt-context]
            [--subagent-snippet] [--dry-run]
spoor doctor [path] [--agent LIST|all] [--scope user|project] [-d PATH] [--json]
spoor completions <bash|zsh|fish|powershell>
    generate shell completions from the command registry
spoor hook <pre-tool|session-start|prompt-context> [--agent NAME]
    what your agent runs; you do not need to
spoor mcp [--timeout 30]
    MCP server on stdio (7 tools)
spoor upgrade [--check] [--version X.Y.Z] [--force] [--dry-run] [-y|--yes]
    install a newer release after verifying its checksum; --check only looks
spoor uninstall [--keep-integrations] [--dry-run] [-y|--yes]
```

`spoor doctor` looks for spoor's own entry in each config that setup changed, and
fails when it is gone. When one of its hooks is missing, or a file that setup
wrote has other contents, it says so and how to repair it, without failing.
`--json` has these remarks, and the steps left for you, in `notes`.

`spoor daemon status` and `spoor doctor` expose watcher health, environment
mismatches (`cache_root`, `SPOOR_CACHE_MB`), and recent warnings/errors from the
bounded local log (`daemon.log`, mode `0600`, rotating to `daemon.log.1` at
`1 MiB`): `watcher_healthy`, `watch_errors`, `degraded_repos`, `env_warnings`,
`recent_errors`, `cache_root`, and `log_path`. On MCP `initialize`, the server
triggers a non-blocking daemon warm-up for indexed watched workspaces
(`rootPath`, `rootUri`, `workspaceFolders`, `cwd`) without ever auto-indexing.
`spoor uninstall` also removes `watched.tsv`, `daemon.log`, and `daemon.log.1`
from the runtime directory.

## Search options

| Flag | Meaning |
|---|---|
| `-i`, `--ignore-case` | Case-insensitive (Unicode-aware, also with `-F`) |
| `-F`, `--fixed-strings` | Literal string instead of regex |
| `-w`, `--word-regexp` | Whole-word matches |
| `-U`, `--multiline` | A match can span several lines |
| `-e`, `--pattern PATTERN` | Explicit pattern (supports dash-prefixed patterns; repeatable) |
| `-g`, `--glob GLOB` | Only paths that match, or not with a leading `!`; repeatable |
| `-t`, `--type TYPE` / `-T`, `--type-not TYPE` | Only files of a language, or all but those; repeatable |
| `-A N`, `-B N`, `-C N` | Lines of context after, before, or on both sides, within the budget |
| `--and TERM`, `--not TERM`, `--near N` | Terms that must also appear, must not, or must be within N lines |
| `--expr EXPR` | The same as one expression, such as `A AND B NOT C` or `A NEAR/3 B` |
| `--budget N` | Token budget over rendered output (alias `--max-tokens`) |
| `--max-per-file N` | Cap matches shown per file |
| `--max-files N` | Cap files shown |
| `--max-line-chars N` | Truncate long lines |
| `--json` | Versioned JSON output, best matches first |
| `--schema v1\|v2` | The JSON format: compact `v2` (default on both CLI and MCP) or legacy `v1` |
| `--order ranked\|walk\|recent` | Best matches first, by path, or newest files first (default: `ranked`, except `-l` which streams fast) |
| `--cursor TOKEN` | Continue a ranked result, or open one group of its rollup; repeat the same pattern, path and options |
| `--overview`, `--no-overview` | Always or never add counts by folder, extension and top files |
| `--also PATTERN` | One more search in the same call and budget, up to 10 in all |
| `--timeout S` | Time limit for a call with `--also` |
| `--modified-since AGE\|TIME` | Only files changed since then, such as `2h` |
| `--changed-this-session` | Only files changed since the daemon began to watch the repo |
| `--session NAME` | With `--json`: do not repeat lines that `NAME` was already sent and that are proven unchanged |
| `--seen refs\|delta\|full` | Name those lines, only count them, or send them again (default: `refs`) |
| `--stats` | What the response cost, on stderr |
| `-c`, `--count` | File paths with counts and an omitted-matches notice |
| `-l`, `--files-with-matches` | Plain path per line, early exit |
| `--scan` | Force a plain parallel scan |
| `--index` | Expect an index: without one, the notice asks for `spoor index` even in a small repo |
| `--no-daemon` | Read `base.bgi` + `delta.bgi` directly, no daemon |
| `--fresh` | Force a parallel walk+stat freshness check |
| `--hidden` | Also search hidden files and folders (the index covers them) |
| `--no-ignore`, `--include-noise` | Broaden scope beyond the index (declares a scan) |
| `--` | End of options: the next argument is the pattern, even if it starts with `-` |

Global flags accepted before or after commands (where supported): `-d`/`--dir PATH`, `--json`, `--color auto|always|never`, `-q`/`--quiet`, `--no-daemon`.

Patterns that start with a dash work three ways:
`spoor search -e '-foo' <repo>`, `spoor search -- '-foo' <repo>`, or `spoor search '[-]foo' <repo>`.

## Defaults

<Numbers
  items={[
    {value: '2,000', label: 'tokens', note: <code>--budget</code>},
    {value: '5', label: 'matches per file', note: <code>--max-per-file</code>},
    {value: '30', label: 'files', note: <code>--max-files</code>},
    {value: '180', label: 'characters per line', note: <code>--max-line-chars</code>},
  ]}
/>

`0` means unlimited for each. Passing `--scan`
together with `--index` is a usage error (exit 2), and so is a missing
search path: a nonexistent root is never silently treated as an empty
result.

When nothing matches, notes on stderr (with `--json`, the keys `diagnostics`
and `suggestions`) say how many files were skipped and why, and which
similar names do match.

## Exit codes

| Command | `0` | `1` |
|---|---|---|
| `search`, `files`, `read`, `def`, `refs`, `graph callers`, `graph callees`, `explore` | Found | Nothing found |
| `graph impact`, `graph path`, `graph deps`, `graph dead`, `graph arch`, `changes symbols` | Answered, even if the answer is empty | The code graph could not be queried |
| `changes dangling` | Clean and complete | Dangling reference found or record incomplete |
| `changes files` | Listed | Nothing changed, and the record is incomplete |
| `edit rename`, `edit replace`, `edit symbol`, `edit insert` | Done, or shown as a diff | Refused or failed |
| `status`, `daemon status` | Usable index, daemon running | No index, no daemon |
| Everything else | Ok | Failed or cancelled |

`2` always means an error in how the command was called, a refused pattern or
a missing folder.

## Environment variables

| Variable | Meaning | Default |
|---|---|---|
| `SPOOR_CACHE_DIR` | Override index location to this user-cache root | unset (new indexes live in `<repo>/.spoor/`; cache root is `~/.cache/spoor/indexes` on Linux, `~/Library/Caches/spoor/indexes` on macOS, `%LOCALAPPDATA%\spoor\indexes` on Windows) |
| `SPOOR_RUNTIME_DIR` | Daemon runtime directory override (`watched.tsv`, `daemon.log`) | `$XDG_CACHE_HOME/spoor` or `~/.cache/spoor` on Linux; `~/Library/Caches/spoor` on macOS; fallback `/tmp/spoor-runtime-<user>` |
| `SPOOR_MAX_WATCHED_REPOS` | Max pinned watched repos (LRU-evicts oldest without writing `nowatch` or removing from `watched.tsv`; `0` = unlimited) | `16` |
| `SPOOR_CACHE_MB` | Daemon cap for cached file contents (MiB) | `256` |
| `SPOOR_REPO_IDLE_S` | Detach an unwatched repo after this idle time (s) | `1800` |
| `SPOOR_DAEMON_IDLE_S` | Daemon exits after this idle time (s) once zero repos remain attached | `900` |
| `SPOOR_SESSION` | Name of the MCP server's session; on the CLI, used only with `--seen` | random per MCP server |
| `SPOOR_SEEN` | MCP: default for `seen` (`refs`, `delta` or `full`) | `refs` |
| `SPOOR_STATE_DIR` | Integration state directory | OS state dir |
| `SPOOR_NO_SETUP` | Installer: skip agent auto-setup when `1` | unset |
| `SPOOR_NO_DAEMON` | Installer & upgrade: skip starting/restarting the daemon when `1` | unset |
| `SPOOR_NO_PATH` | Windows `install.ps1`: skip modifying the User `PATH` when `1` | unset |

## Output rules worth knowing

<Mascot pose="found" aside />

- Text output that leaves something out says how much in its last line.
- In text mode, control characters other than tabs render as `\u{a}`, and a
  file name that looks like an output line gets a `./` prefix, so neither
  names nor matched lines can forge output. `--json` carries both exactly.
- Regex and `-F` share one engine, so `-i` and `-w` follow Unicode in both
  (`-F -i año` finds `AÑO`).
