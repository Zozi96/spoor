## What this is

spoor is indexed code search, a Code Graph and Structured Edits for coding agents: one binary (CLI, MCP server and background daemon) written in **Blood**, a pre-alpha language pinned to exactly **0.0.30** (`package.lock`, `build.sh`, CI). Building also needs Clang 16+. `blood guide` documents the language, and the `blood` skill, if installed, covers it too.

Capitalized terms (Index, Nomination, Budget, Session, Edge Confidence, ...) are defined in `GLOSSARY.md`, each with synonyms to avoid. Use them in code, docs and messages.

## Commands

```sh
blood pkg fetch                                       # once: verifies pinned packages (regex, walk, watch)
blood check                                           # typecheck and ownership, under a second
./build.sh                                            # release build to ./spoor
blood test                                            # all unit tests
blood test src/budget/budget_tests.blood              # one file
blood test src/query/query_tests.blood -k "long literals"   # one test, by name substring
```

There is no formatter (`blood fmt` does not exist). `blood lint` runs, but reports many existing advisories and is not part of CI.

The end-to-end harnesses take the binary as an argument, so rebuild first. `CONTRIBUTING.md` lists the ones that must pass before a PR; `ci.yml` runs those and more on Linux (`test_upgrade.py`, `test_cli_v06.py`, `test_wave*_v030.py`), and its two jobs are required checks on `main`.

```sh
sh tests/test_cli.sh ./spoor                          # CLI, daemon and index; the broadest one
python3 tests/test_refs.py ./spoor                    # likewise test_symbols, test_explore, test_session, test_dangling, test_integrations
python3 tests/gen_fixture.py /tmp/small && python3 tests/mcp_client.py ./spoor /tmp/small
```

Run them as a non-root user (some cases need permission failures). They set `SPOOR_RUNTIME_DIR` to a temporary folder so they do not touch your own daemon; do the same when trying a build by hand. In CI, `test_session.py` does not run on macOS.

Checks for particular changes:

- **Search behavior:** `python3 bench/parity.py <repo> <queryfile> ./spoor` (query files: `bench/queries-*.tsv`).
- **`graph(mode="explore")` or callers:** `python3 bench/explore_gates.py ./spoor` (downloads four corpora once).
- **Order of the answers to questions in words, or of affected tests:** `python3 bench/commit_gates.py ./spoor <released binary>` on the design set. The held-out set is for the final check, never for tuning.
- **Website** (`website/`, Docusaurus): `npm ci && npm run typecheck && npm run build`; `npm start` for the dev server.

## Architecture

`src/` has one directory per module, and directory `src/x/` is namespace `spoor.x`. `src/main.blood` is only the composition root. Tests are sibling `*_tests.blood` files. Decisions are in `docs/adr/`, and code comments cite them by section (`ADR-0005 §11`).

**The Index stores facts, never verdicts.** It only nominates files to read; every reported match is verified against live file content. So a search gives the same results by three routes, and must keep doing so:

1. through the daemon (`daemon/`),
2. from the mmap segments on disk (`--no-daemon`),
3. by reading every file (`--scan`).

When a route cannot be used, the search falls back to another and says why on stderr, or in the result for MCP. Nothing is dropped in silence: what the Budget leaves out is counted.

### Path of a search

`cli/` or `mcp/` → `ask/` picks the route (`spoor search` picks its own, to announce it before reading) → `query/` compiles the pattern and derives its Required Text → `index/` nominates → `search/` reads and verifies → `rank/` orders → `budget/` renders within the token Budget → `contract/` holds the JSON schema markers and Cursors. `explain/` works out why a search found nothing.

- **CLI:** `cli/spec.blood` is the single declarative registry that drives parsing, `--help`, typo suggestions and completions; `cli/dispatch.blood` routes to handlers. Add commands and flags in the spec.
- **MCP:** exactly 7 polymorphic tools in `mcp/server.blood`. New capabilities become a `mode`/`op`/parameter, not a new tool: `tests/mcp_client.py` pins each tool's properties and caps the `tools/list` reply at 7,200 bytes. Searches run in a killable `mcp-worker` child process, because a regex match in progress cannot be interrupted.

### Index, Code Graph and daemon

- **Files on disk**, normally in `<repo>/.spoor/` (or `<gitdir>/spoor/` for linked git worktrees on POSIX, falling back to the user cache): `base.bgi` (immutable) + `delta.bgi` (overlay), and `graph.bgi` + `graph_delta.bgi`, built in the same pass over the files. Deltas and graph segments are bound to the header hash of `base.bgi`; formats are in `index/format.blood` and `graph/format.blood`. `history.bgi` (`graph/history.blood`) is optional and bound to nothing: what changed together in past commits, only ever a hint for the order.
- **git:** `git/` is the only module that runs `git`, for `--base` and the history, under the rules of ADR-0012. spoor works without it, and hooks never use it.
- **Symbols:** `symbols/` recognizes definitions and references lexically, per language family, with no external parser. `graph/` resolves them into edges tagged with Edge Confidence. `define/`, `refs/` and `explore/` work without a graph, on live files.
- **Daemon:** one per user, for all repos, over loopback TCP with a token from `daemon.info`. `registry_actor` spawns one `per_repo_actor` per attached repo, which alone owns that repo's state (mmap, watcher, overlay), so a slow repo never holds up the others; connection workers verify files in parallel, and compaction runs in a pool of its own. The daemon also holds the change Journal and Session memory, and logs to `daemon.log`, which `spoor doctor` reads. Clients replace a daemon of another version.
- **Protocol:** changing the layout of a request or reply in `daemon/protocol.blood` means giving that `OP_*` a new number, so that mismatched clients and daemons fall back instead of misreading. The exception is optional fields appended at the end, which the reader takes only if they are there (`OP_PING`).

### Agent integrations

- `hook/` answers agents' hook calls. Hooks inform and never decide: a note must not carry a permission decision, and a search is redirected only to an equivalent one (ADR-0007).
- `integrate/` implements `spoor setup` and `doctor`. `integrate/templates.blood` embeds byte-for-byte copies of files in `skills/` and `integrations/`, and `integrations/antigravity/skills/spoor/` is a copy of `skills/spoor/`. Edit all copies together; `tests/test_integrations.py` fails if they differ.

## Docs that move together

- User-visible changes go under `[Unreleased]` in `CHANGELOG.md`, which the website renders as its changelog page.
- Website docs exist in English (`website/docs/`) and Spanish (`website/i18n/es/docusaurus-plugin-content-docs/current/`).
- `website/src/lib/budget.ts` mirrors `src/budget/budget.blood`; change both.
- The poses of the mascot are in `docs/assets/mascot-*.svg`, and `website/static/img/mascot/` has copies without the prefix; change both. The website's mascot page and `docs/assets/brand-design-note.md` say where each pose belongs. The paw stays the logo. In videos the mascot is the 3D model of the `bloodshot-launch-video` skill.
- Do not state spoor version numbers in documentation prose, badges or chart captions; only `CHANGELOG.md` and historical sections of `BENCHMARKS.md` carry them.
- Pushing changes to `website/` or `CHANGELOG.md` on `main` deploys the site.

## Agent skills

### Issue tracker

Issues and specs live as GitHub issues in `Zozi96/spoor`, managed with the `gh` CLI. See `docs/agents/issue-tracker.md`.

### Triage labels

The five default labels: `needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human`, `wontfix`. See `docs/agents/triage-labels.md`.

### Domain docs

Single-context: one `GLOSSARY.md` and `docs/adr/` at the repo root. See `docs/agents/domain.md`.

### Releases

To release, publish, tag or bump a version, follow `.agents/skills/spoor-release/SKILL.md`. Never edit version numbers by hand.
