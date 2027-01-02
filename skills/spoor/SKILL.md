---
name: spoor
description: Indexed code search within a token budget (`spoor` CLI and MCP tools). Use it before you grep or glob a codebase when spoor is installed or the repo has a spoor index, when a spoor search finds nothing, leaves matches out, refuses a pattern or scans, and to install, uninstall, index or connect spoor.
license: MIT
---

# spoor

spoor finds the lines that match a pattern and shows as many as fit a token budget, the most useful first in `search_code` and `--json`. Every match is checked against the files as they are now, so results are never stale. The Index only makes searches faster; it does not change what they find.

## Pick the interface

- **MCP tools (7 polymorphic tools)**, when available (`path` is optional and may be relative: the default is the server's working directory; pass an absolute path when that is not your project):
  - `search_code` — full parity with `spoor search` (including `globs`, `types`, `types_not`, `before_context`, `after_context`, `context`, `multiline`, `must`, `must_not`, `near_lines`, `expr`, `files_only`, `files_with_matches`, `max_per_file`, `max_files`, `max_line_chars`, `hidden`, `no_ignore`, `include_noise`, `scan`, `index`, `no_daemon`, `fresh`, `budget`, `json`, and `schema`: defaults to compact `spoor.search/v2`, pass `"v1"` for legacy), plus `cursor`, `order`, `overview`, `also`, `modified_since`, `changed_this_session`, `seen`, and `session`.
  - `find_files` — zero-walk filename, path substring/fuzzy, glob, and type discovery straight from daemon RAM on indexed repos (`"schema":"spoor.files/v1"` with `json: true`).
  - `read_code` (deferred) — **Surgical Read** of a targeted line range, `<file>#L<line>` anchor window, enclosing function, named symbol body, or file outline with 64-bit FNV-1a content hashes (for `edit_code` `expected_hash` or surgical slices), sharing **Session** memory with `search_code` (`"schema":"spoor.read/v1"` with `json: true`).
  - `graph` — **Code Graph** and symbol queries with 0 LLM tokens and explicit **Edge Confidence** (`import_resolved`, `scope_resolved`, `name_match`). `mode`: `explore` (accepts single symbols, `Type.method`, `module::symbol`, multi-symbol queries with auto `call_path`, file paths, questions in words (two-stage BM25; `missing` lists words found nowhere, `weak match` suggests retrying with other words), stack traces (after a failure, pass the whole stack trace to `explore`; `-` reads stdin on the CLI), and body terms via hybrid trigram+graph lookup; returns verbatim on-disk `<n>\t<line>` source from daemon RAM with automatic **Session** **In Context** deduplication within a 3,000-token default **Budget**, so do **not** re-open shown lines with `Read`; a `text check` line closes the caller list against the **Index**, so do not search for more callers, and `+N more callers` says when the list is cut; a `path` that names one file is a hint, widened with a `note` when the target is defined elsewhere; pass `compact: true` for metadata only, `session`/`seen` for subagent isolation or `full`/`delta` modes, or `scan: true` for live search), `def` (with `outline: true` for file outlines), `refs`, `callers` (each caller with the text of its call, closed by the same `text check`), `callees`, `impact` (N-hop transitive blast radius + `changed: true`; seeds on definitions only — for attributes, constants and flags use `refs`/`search_code`, which see the reference sites impact cannot), `call_path` (`target` → `to`), `file_deps` (`deps_mode`: `importers|dependencies|cycles|all`), `dead_code` (notes dynamic-dispatch/entrypoint limits), and `arch_map` (**Architecture Map** hubs + communities).
  - `workspace_changes` (deferred) — live daemon **Journal** diffs (or merge base vs disk with `base`, e.g. `"main"`): `mode: "files"` (added/modified/deleted paths), `mode: "symbols"` (added/signature-changed/deleted **Definitions**), or `mode: "dangling"` (**Dangling References** to deleted files and to renamed or removed **Definitions**). Run `dangling` after a rename, a move or a removal, with no names: it finds what went away since the daemon began to watch. Its `note` lists the names it left out; ask for those with `removed_defs`. To review a branch: `workspace_changes(mode="symbols", base="main")`, then `mode="dangling"`, then `graph(mode="impact", changed=true, base="main")`.
  - `edit_code` (deferred) — **Structured Edits** (`op`: `rename_symbol`, `batch_replace`, `edit_symbol`, `insert_after_symbol`). Multi-file ops default to `dry_run: true` returning an **Edit Plan** and require `confirm: true` to apply with atomic rollback; single-file ops require `expected_hash` from `read_code`. Every applied edit refreshes the **Index**/**Code Graph** synchronously and checks for **Dangling References**.
  - `index_manage` (deferred) — `action: "status"` (inspect **Index** health, pending changes, daemon status), `action: "build"` (build/refresh **Index** in `<repo>/.spoor/` by default with a self-ignoring `.gitignore`; existing cache indexes in `~/.cache/spoor/indexes/<hash>/` are kept, `local: true` explicitly selects `<repo>/.spoor/`, and `SPOOR_CACHE_DIR` overrides to the cache), `action: "watch"` (ensure the **Index** exists and pin it in the daemon for live background updates), `action: "unwatch"` (flush, unpin, and disable automatic background watching), or `action: "drop"` (detach and delete **Index**).
- **`spoor` CLI** otherwise, or when running directly in the shell.
- **Neither**: installing runs a script from the internet or builds from source, so ask the user first, then follow [references/setup.md](references/setup.md). Until then use your usual search tool.

If a `PreToolUse` hook redirects a built-in `Grep`/`Glob` or shell `rg`/`grep`/`git grep`/`find`/`fd`/`fdfind` call in an indexed or large repository (500+ searchable files), run the exact MCP call or `spoor` command suggested in the hook message. It only does so when spoor finds what that call would find; the message says when ignored or generated files are left out and which options add them. In Claude Code it also waits until spoor may run without asking, so a search that is not redirected is no sign that spoor is missing. On indexed repos, `SessionStart` warms the daemon, attaches watched repos, and may include a compact `hot map` (< 250 tokens) — it **never auto-indexes silently**. Editing a widely referenced Tier 1 **Definition** (15+ files), removing or renaming a referenced **Definition**, or deleting a referenced source file (`rm`/`git rm`/`apply_patch`) adds a fan-out or **Dangling Reference** note. The note is advice: it neither blocks nor approves the call. An opt-in `UserPromptSubmit` hook (`spoor setup --prompt-context`, off by default and experimental, Claude Code and Codex CLI only) may prepend a short verified-live `graph(mode="explore")` excerpt before your first turn; treat its shown lines as already read and do not re-read them. If a prompt is trivial or a repository is unindexed, the hook stays silent.

To connect or verify integrations across Claude Code, Antigravity, Codex, OpenCode, Grok Build, Hermes Agent, Factory Droid, Gemini CLI, GitHub Copilot (VS Code / CLI / JetBrains), Devin (formerly Windsurf), Kiro, and Qwen Code (`spoor setup`, `spoor doctor`), or to uninstall spoor (`spoor uninstall`), follow [references/setup.md](references/setup.md).

## Search, Find, Read, Graph, and Edit

```sh
spoor search 'fn \w+_handler' <path>              # regex
spoor search -F 'main(' <path>                    # literal text
spoor search -t py -g '!*_test.py' -C 2 foo <path> # type/glob filter + budgeted context
spoor search -U 'struct\s+\w+\s*\{' <path>        # multiline regex
spoor search --expr 'auth AND token NOT mock' -d <path>
spoor search parse_config <path> -c               # each file with its number of matching lines
spoor files handler -d <path> -t ts -g '!*.test.*' # zero-walk file finder from daemon RAM
spoor read src/app.py#L42 --enclosing             # Surgical Read with content hash (or: read <file> <symbol>)
spoor def QuerySet <path>                         # where a name is defined (auto Code Graph)
spoor read <file> --outline                       # all definitions in one file, in order
spoor refs parse_datetime <path>                  # classified references, grouped by scope
spoor explore QuerySet <path>                     # verbatim on-disk code + graph (3,000 tok default; --compact for metadata)
spoor graph callers parse_datetime <path>         # callers (auto Code Graph, lexical fallback)
spoor graph callees parse_datetime <path>         # body callees (auto Code Graph, lexical fallback)
spoor graph impact core_leaf <path> --hops 3      # blast radius; affected_tests ranked by verified name/path evidence (test support last)
spoor graph path main core_leaf <path>            # shortest call path over graph.bgi
spoor graph deps cycles -d <path>                 # importers, dependencies, all, or Tarjan SCC cycles
spoor graph dead <path>                           # definitions whose name nothing else has (caveat always shown)
spoor graph arch <path> --top 10                  # Architecture Map (hubs + module communities)
spoor changes files <path>                        # Journaled added/modified/deleted (or symbols|dangling; --since 2h; --base main)
spoor edit rename old_fn new_fn <path>            # Edit Plan preview (--apply to write with rollback)
spoor edit replace 'old' 'new' <path> -t py       # scoped batch_replace preview (--apply to write)
spoor edit symbol file.py fn --expected-hash H --body 'CODE'  # replace body; without --body reads stdin
spoor edit insert file.py fn --expected-hash H --body 'CODE'  # insert immediately after definition
```

`-i` ignores case, `-w` matches whole words, `-U` enables multiline matching, `-g`/`--glob` filters paths (leading `!` negates), `-t`/`--type` and `-T`/`--type-not` filter by language/file type, and `-A`/`-B`/`-C` add **Budget**-bounded context lines (excluded from match counts). Short flags may be bundled (`-iFw`, `-C2`), global flags (`-d`/`--dir`, `--json`, `--color`, `-q`/`--quiet`, `--no-daemon`) work before or after the command, and `--flag=value` is accepted everywhere. `--json` defaults to compact `spoor.search/v2` on both the CLI and MCP `search_code` (`--schema v1` / `schema: "v1"` opts into legacy v1); plain-text `search` defaults to `--order ranked` (except `-l`, which streams paths fast; pass `--order walk` for path order). `<path>` is one folder or one file. `spoor read` also accepts an optional positional `<symbol>`. `spoor def` accepts `--json` (`"schema":"spoor.symbols/v1"`), `--budget`, `--max-per-file`, `--max-files`, `--max-line-chars`, `--cursor`, `--overview`/`--no-overview`, and the same index/filter flags; Tier 2 languages are labeled low confidence, and prose/data yield none. `spoor refs`, `spoor graph callers`, and `spoor graph callees` accept `--json` (`"schema":"spoor.refs/v1"` or `"spoor.graph/v1"` when served from the Code Graph), `--budget`, `--max-per-file`, `--max-files`, `--max-line-chars`, and the same index/filter flags; lexical fallback matches by name without type resolution and always states how many definitions exist. `spoor explore` (default verbatim on-disk code + graph, `--compact` for metadata, `--session`/`--seen` for deduplication, `--no-graph` for lexical fallback) and `spoor graph impact|path|deps|dead|arch` query the persistent zero-token **Code Graph** (`graph.bgi` + live `graph_delta.bgi`).

Patterns are close to ripgrep's, with these differences from what you may expect:

- Alternation is `a|b`. The grep spelling `a\|b` looks for a literal `|` and quietly finds nothing.
- A match stays within one line unless `-U`/`--multiline` is passed.
- Lookbehind, backreferences and nearly all lookahead are refused. Search for the simpler pattern and filter the results yourself.
- A pattern that starts with `-` can be passed with `-e`/`--pattern` (`spoor search -e --dry-run <path>`) or after `--` (`spoor search -F -- --dry-run <path>`). In regex mode (not `-F`), the bracket form also works: `'[-]-dry-run'`. (The `search_code` MCP tool does not parse CLI options, so it needs neither.)
- `--flag=value` (for example `--budget=4000`) and `--flag value` are both accepted.

## Read the result before you conclude

| You see | It means | Next |
|---|---|---|
| `... (+N omitted matches across M files; ...)`, or `"truncated":true` | You have part of the matches | See "When matches are left out" |
| `next cursor: ...`, or `"next":"..."` | There is another page | Pass it as `cursor`, see below |
| `rollup: ...`, or `"rollup"` | Most matching files are left out; these are counts by folder, extension and top files | Open the group you want with its cursor |
| `(+N identical)`, or `"repeats":N` | N other lines read the same; they come later | Nothing |
| `0 examined` | No file was searched, usually because the path is wrong | Fix the path, then search again |
| Files examined, `0 matched` | Nothing in the files searched. A note, or `"diagnostics"`, counts the files that were skipped and why | See "Before you say it does not exist" |
| `did you mean: ...`, or `"suggestions"` | These spellings do match, as often as it says, in the files searched | Search again with the one you meant |
| `the index is behind the files ...`, or `"index":"stale"` | The search can have missed new or changed files | Repeat it with `--fresh` |
| `scanning (...)`, or `note: read every file, ...` | Slower, but just as complete | Nothing, or see "Index" if you will search a lot |
| `the Index leaves out <dir> (ignore rules or noise)` | That folder is excluded from the parent Index; spoor read it directly instead of returning empty | Results are live; graph-only modes (`impact`, `call_path`, `file_deps`, `dead_code`, `arch_map`) need an indexed folder |
| `[in context: path:40-41, unchanged]`, or `"in_context"` | You were sent these lines earlier in this Session, and they are proven unchanged | Use what you have. If you no longer have it, repeat with `seen: "full"` |
| `changed since it was sent`, or `"changed_since_sent"` | The file is not what you saw before | Go by the new lines; read the file again before you edit it |
| `(shown for query N)`, or `"shown_elsewhere"` | Another query of the same call shows this line | Look there |
| Exit code 2, or `pattern refused` | The search did not run. This is not "no matches", which is exit code 1 | Fix the pattern or option |

### When matches are left out

`search_code` and `--json` rank what they show: definitions first, then other code, then docs and tests, then vendored or generated files. So the first page usually answers "where is this defined?". For more, repeat the same call with the cursor you were given:

```sh
spoor search parse_config <path> --json --cursor <cursor>
```

Keep the pattern, path and options the same, or the cursor is refused; only the budget, `max_files` and `json` may change. A cursor from a rollup shows just that folder, extension or file. Plain CLI text defaults to `--order ranked` with cursors (except `-l`, which streams paths fast); pass `--order walk` for path order, and `--overview` for a rollup.

Three separate caps apply: 30 files (`--max-files`), 5 lines per file (`--max-per-file`) and 2000 tokens (`--budget`). The notice only mentions the token budget (`--max-tokens` is the same option), but raising it does nothing when another cap did the cutting.

To find an example or a definition, make the pattern or the path more specific. When the task needs every occurrence, such as a rename or "who calls this?", get the complete list of files and work through it:

```sh
spoor search old_name <path> -c --budget 0 --max-files 0
```

`0` lifts a cap. Counts such as `(12 matches)` are matching lines and are exact even when lines are left out. A result is complete when there is no omitted notice. The MCP `search_code` tool supports the same caps (`budget`, `max_files`, `max_per_file`, `max_line_chars`, `files_only`, `files_with_matches`).

### Ask for several things, or only for what is new

- **Several searches in one call** share one budget and do not repeat each other's lines: `also: [{"pattern": "..."}]` in MCP, `--also PATTERN` on the CLI, up to 10 in all.
- **Boolean and proximity queries:** `--and TERM`, `--not TERM`, `--near N`, or `--expr 'A AND B NOT C'` (`A NEAR/N B`).
- **Recent work:** `modified_since: "2h"` (`--modified-since 2h`) or `changed_this_session: true` (`--changed-this-session`) search only files that changed. `order: "recent"` (`--order recent`) puts them first.
- **A search, read, or explore you repeat:** in MCP (`search_code`, `read_code`, `graph` in `explore`, `def`, `refs`, `callers`, or `callees`), lines you were already sent come back as references (`[in context: ..., unchanged]`), which leaves more room for new ones. `seen: "delta"` only counts them, `seen: "full"` sends everything again.
- **In a subagent,** pass a `session` name of its own with every call, or `seen: "full"`. Otherwise you can get references to lines that only another agent was sent.

On the CLI, nothing is held back unless you pass `--json --session NAME` (or `--session NAME` on `spoor read` / `spoor explore`, which also honors `SPOOR_SESSION`).

### Before you say it does not exist

These are skipped by default (in normal text output, the `scope:` line shows which filters were on; `-c`/`--count` omits those flags):

- files ignored by `.gitignore` (`--no-ignore` searches them)
- files and folders whose name starts with a dot, such as `.github/` and `.env` (`--hidden`; `BGIDX002` Indexes cover hidden files directly without falling back to **Scan**)
- noise: lockfiles, minified and generated code, `node_modules/`, `target/`, `dist/`, `bin/`, nested linked git worktrees and similar (`--include-noise`)
- binary files, always

A search that finds nothing counts what it skipped for each of these reasons (`"skipped"` in JSON; a file can count for several), files of the repo outside `<path>` (`outside_path`), and files it could not read. No count for a reason means that nothing was skipped for it, so there is no need to search again with that option. The exception is `"partial":true` (in text, `time ran out`): then counts can be too low or missing.

Keep the default **Index** and **Budget** on your first search: do **not** pass `--no-ignore` / `no_ignore: true` or `--include-noise` / `include_noise: true` preemptively, because both force a full **Scan** instead of using the **Index**. Only add each option that `"skipped"` reports when you actually need those skipped files (or when explicitly targeting an ignored or noise path — explicitly targeting a hidden folder such as `/repo/.github` or `/repo/.agents/...` searches its non-hidden children directly while still skipping dot-prefixed entries inside it unless `hidden: true`; `/repo/bin` still needs `include_noise: true`, and a git-ignored path still needs `no_ignore: true`, including for a single file). Note that `hidden: true` uses a `BGIDX002` **Index** directly without falling back to **Scan**.

## Index

An Index pays off and hooks activate from 500 searchable files. Below that, a repo with no Index is scanned, which is already fast there; an existing Index is used at any size.

```sh
spoor index [build] <repo>  # build or update its index in <repo>/.spoor/ (--local is explicit)
spoor status <repo>         # unified index, Code Graph, daemon, and changes overview
spoor index status <repo>   # detailed index and Code Graph state
spoor index watch <repo>    # ensure indexed and keep pinned in the daemon (active by default)
spoor index unwatch <repo>  # flush, unpin, and disable automatic background watching
spoor index drop <repo>     # delete it (--dry-run previews)
```

- **Zero git pollution by default.** New Indexes live under `<repo>/.spoor/` with a self-ignoring `.gitignore` (`*`), leaving git status clean. An existing cache Index (`~/.cache/spoor/indexes/<hash>/` or OS user-cache equivalent) is kept without re-indexing; `SPOOR_CACHE_DIR` overrides to the cache, read-only repositories fall back there automatically, and `--local` explicitly selects `<repo>/.spoor/`.
- **Index the repo root, not its subfolders.** A search of a subfolder uses the parent repo's Index, scoped to that subfolder, so one root Index serves the whole tree. Build a separate Index only for a folder you search as a standalone root.
- **Once is enough (watch is active by default).** In the default daemon mode, indexed repos stay watched and pinned in the daemon without idle eviction, persisting changes to `delta.bgi`/`graph_delta.bgi` and compacting `base.bgi` automatically in the background (run `spoor index unwatch <repo>` to opt out, or `spoor index watch <repo>` to re-enable). With `--no-daemon`, a search reads the Index as it is on disk, so pass `--fresh` to catch files added since the Index was built. Index again when spoor says the Index cannot be used, for instance after the repo was moved or spoor was upgraded.
- **The pattern decides whether the Index helps.** Every alternative needs at least 3 literal characters in a row: `parse_config|load_config` uses the Index, `parse_config|[0-9]+` reads every file.
