---
description: "How spoor works: binary mmap trigram index (base.bgi + delta.bgi), code graph, nomination and exact verification, the global daemon, freshness, and the token budget."
sidebar_position: 5
---

# How it works

<ol className="archFlow">
  <li className="archStep">
    <span className="archBadge" aria-hidden="true">01</span>
    <div className="archStepBody">
      <div className="archStepTitle">Agent / you</div>
      <p>Claude Code, OpenCode, Codex, Antigravity, Grok Build, Hermes, or a shell.</p>
    </div>
  </li>
  <li className="archStep">
    <span className="archBadge" aria-hidden="true">02</span>
    <div className="archStepBody">
      <div className="archStepTitle">CLI or MCP server</div>
      <p><code>spoor search</code>, hooks, or the <code>search_code</code> MCP tool. Same engine underneath.</p>
    </div>
  </li>
  <li className="archStep">
    <span className="archBadge" aria-hidden="true">03</span>
    <div className="archStepBody">
      <div className="archStepTitle">Global daemon</div>
      <p>Token-authenticated loopback server. LRU content cache, live file watcher, background persistence.</p>
    </div>
  </li>
  <li className="archStep">
    <span className="archBadge" aria-hidden="true">04</span>
    <div className="archStepBody">
      <div className="archStepTitle">mmap trigram index</div>
      <p><code>base.bgi</code> + <code>delta.bgi</code> per repo, with the code graph beside them. Candidate files only; matches verified exactly.</p>
    </div>
  </li>
  <li className="archStep">
    <span className="archBadge" aria-hidden="true">05</span>
    <div className="archStepBody">
      <div className="archStepTitle">Your files</div>
      <p>Read at index time and at verification. Never uploaded, and changed only by an edit you ask for.</p>
    </div>
  </li>
</ol>

## The index stores facts, never verdicts

A repository index lives in `<repo>/.spoor/` by default, with its own
self-ignoring `.gitignore` (`*`), so the repository stays clean. An index
already in your user cache (`~/.cache/spoor/indexes/<hash>/` on Linux,
`~/Library/Caches/spoor/indexes/<hash>/` on macOS) is kept and used without
re-indexing. `SPOOR_CACHE_DIR` overrides the location to the user cache, a
repository where the local directory cannot be created or written falls back
there automatically, and `spoor index --local` explicitly selects
`<repo>/.spoor/`. Linked git worktrees store their index in their own git
folder (`<gitdir>/spoor/`) on POSIX so the worktree stays clean and
`git worktree remove` deletes the index with it (falling back to the user
cache on Windows or read-only git folders, with daily cleanup of deleted
worktrees). When a main checkout is indexed and watched, opening a new linked
worktree starts building its own index in the background (one at a time,
announced in the session note; opt out with `SPOOR_WORKTREE_INDEX=0`,
`spoor index drop` in the worktree, or `spoor index unwatch` on main). It has two binary segments for search:

- **`base.bgi`**: the immutable base segment. Header (magic `BGIDX002`,
  format version, FNV-1a header hash), file records (path, mtime, size,
  binary flag), a 257-entry first-byte fanout, a trigram directory, and
  postings encoded as dense bitsets or delta-varint lists.
- **`delta.bgi`**: an incremental overlay bound to the base segment's
  header hash, holding new/changed files and tombstones for deleted ones.
  It compacts back into a new base when stale IDs exceed 15% or overlay
  files exceed 2,000.

The same pass writes the **code graph**, `graph.bgi` and its overlay
`graph_delta.bgi`: definitions, imports and calls, read from the text without
a model, a parser or an LSP. Each edge says how sure it is:
`import_resolved`, `scope_resolved` or `name_match`. For questions in words,
`graph(mode="explore")` runs a two-stage lookup over the same index without
extra stored data: index trigrams and path words nominate the top 25 files,
then top-of-file and per-definition pieces are scored with deterministic
integer BM25 and missing words are reported explicitly.

For a query, spoor extracts the pattern's *required text*: literal runs of
3+ bytes that must appear in every match. Each run is cut into three-byte
pieces (trigrams), and their file lists intersect in the index to
**nominate** a small candidate set. Every candidate is then verified
exactly, in parallel (with SIMD fast paths), against current file content
using a linear-time regex engine. Because verification is exact and the
index can only over-include, indexed, daemon, and `--scan` results are
identical; the parity suite proves this on every release.

<QueryLab />

An index only serves the folder and format it was built for. With an
index in an older format, or in a tree that was moved or copied, search
falls back to a declared scan until the next `spoor index` rebuilds it.

## Optional `git` helper

spoor needs no `git`, but can ask an installed one what only it knows. Only
`src/git/` runs it (ADR-0012):

- It takes the first `git` in an absolute directory of `PATH` that is neither
  inside the repository asked about nor inside the one of the current folder.
- Every call runs with `-C <root>`, which keeps git's own `safe.directory`
  check, and refuses a `core.worktree` that points elsewhere.
- No program that the repository chose runs: inherited git, pager and config
  variables are cleared, and `core.fsmonitor`, `core.hooksPath`, `core.pager`,
  `diff.external`, `textconv`, `filter.*` and `log.showSignature` are turned
  off. If a filter cannot be turned off because of its name, git is not run
  and the answer says why.
- No call reaches the network (`GIT_NO_LAZY_FETCH=1`,
  `GIT_ALLOW_PROTOCOL=none`), takes a lock or asks anything.
- Each call has a time limit (5 s in a request, 30 s in the background) and a
  limit on its output, and none runs inside agent hooks.

`spoor doctor` shows which `git` it uses and its version.

When git history is available, the daemon builds an optional `history.bgi`
co-change sidecar in the background on its compaction pool (up to 5,000
non-merge commits, skipping commits over 30 files, lockfiles, and changelogs,
keeping the top 20 neighbors per file). It is not bound to the **Index** or
**Code Graph** hash and is shared by linked worktrees from their main checkout.
`graph(mode="impact")` uses it only as a ranking hint for `affected_tests` and
within-hop ties in `impacted_files`, plus an explicit trailing
`often changed together, no code link:` line (`changed_together` in JSON);
it never adds an **Edge Confidence** level or enters `callers`, `refs`,
`dangling`, or `dead_code`. Shallow clones with fewer than 200 commits,
non-git folders, and missing or damaged sidecars degrade cleanly to the
graph/name/path order, and `spoor index status` reports `history:`.

## The global daemon

One daemon per user serves all attached repos:

<DaemonLab />

<Mascot pose="resting" aside />

- **Discovery & auth**: on Linux the runtime directory resolves from
  `SPOOR_RUNTIME_DIR`, `$XDG_CACHE_HOME/spoor`, or `~/.cache/spoor` (no longer
  alternating with `$XDG_RUNTIME_DIR/spoor`), falling back to per-user
  `/tmp/spoor-runtime-<user>` on Linux and macOS (macOS uses
  `~/Library/Caches/spoor` otherwise). The directory is `0700`; `daemon.info`
  is `0600` and holds the loopback TCP port (`127.0.0.1`, ephemeral) and a
  256-bit random token. Every RPC validates the token in constant time.
- **Per-repo actors & compaction pool**: dynamic per-repo actors isolate
  attached repos from each other (no cross-repo head-of-line blocking),
  `OP_PING` reads shared state lock-free, and a 2-worker background compaction
  pool compacts segments without stalling searches.
- **Live freshness & recovery**: each attached repo has a filesystem watcher.
  Every search first drains queued watch events synchronously without
  waiting: on Linux (`inotify`) an edit is visible on the next query,
  while on macOS (`FSEvents`) the OS can deliver events shortly after
  the write. Noise directories (`obj`, `.pytest_cache`, `.mypy_cache`,
  `.ruff_cache`, `bin` outside `src`, and nested linked git worktrees) are
  filtered before directory reconcile; `OP_RELOAD` and `index watch` reconcile after attach
  (`skip_reconcile: false`) so edits during index build are not missed.
  Dead watcher streams reopen with exponential backoff (`2 s..60 s`) plus
  reconcile every `2 s` and report degraded status (`watcher_healthy`,
  `watch_errors`). Dirty overlays auto-persist to `delta.bgi` after 2 s or
  100 edits, and on detach/shutdown, with exponential backoff (`2 s..300 s`)
  on persist or compaction failures.
- **Shared cache**: a 16-shard LRU cache of file contents (default
  256 MiB, `--cache-mb` / `SPOOR_CACHE_MB`) is shared across repos, so
  repeat searches often never touch disk. `SPOOR_CACHE_MB` caps only cached
  file contents. `spoor daemon status --json` also tells, for each repo, what
  the overlays, the mapped segments and the decoded **Code Graph** and history
  take, and on Linux the memory of the whole daemon (`rss_bytes`). There it
  gives back what it has no use for after a few seconds without requests.
- **Lifecycle, persistence & diagnostics**: watch mode is **active by default**
  on every indexed repo. Watched repos stay pinned in the daemon without
  idle eviction, draining filesystem events every second and
  auto-persisting/compacting in the background even with zero queries, and
  are persisted in `watched.tsv` (`0600`) so daemon startup restores them
  asynchronously (pruning missing or unwatched entries).
  `SPOOR_MAX_WATCHED_REPOS` (default `16`, `0` = unlimited) LRU-evicts the
  oldest pinned repo without writing `nowatch` or removing it from
  `watched.tsv`. Run `spoor index unwatch` (which writes `<idx_dir>/nowatch`)
  to opt out: unwatched repos detach after 30 idle minutes, and the daemon
  exits after 15 idle minutes with zero attached repos (`SPOOR_REPO_IDLE_S` /
  `SPOOR_DAEMON_IDLE_S`). `spoor index watch` re-enables watching (and
  builds the index first if missing). A bounded local log (`daemon.log`,
  mode `0600`, rotating to `daemon.log.1` at `1 MiB`) surfaces recent errors
  through `spoor doctor` and `spoor daemon status`. MCP `initialize` triggers
  a non-blocking daemon warm-up for indexed watched workspaces (never
  auto-indexing). `spoor daemon stop` flushes everything before exiting
  (also stopping any legacy Linux `$XDG_RUNTIME_DIR/spoor` daemon),
  version-mismatch restarts wait up to `3 s` for shutdown, `install.sh`
  stops existing daemons before restarting, `spoor uninstall` removes
  `watched.tsv` and `daemon.log*`, and shutdown only removes `daemon.info`
  if it still holds that daemon's own token. A daemon whose `daemon.info` is
  deleted, or replaced by another daemon's, exits within seconds, because no
  client can find it any more.

## When it scans instead

spoor degrades transparently, and always says so on stderr, when:

- the repo has no index, whatever its size,
- broadened filters (`--no-ignore`, `--include-noise`) exceed the index
  scope; `--hidden` does not, since the index covers hidden files,
- the pattern has no literal run of 3+ bytes (for example `[0-9]{4}`);
  even these skip the filesystem walk when an index exists: the daemon
  scans live indexed files from its cache, and `--no-daemon` enumerates
  them from the mapped segments.

## The budget

Results are shaped before they reach an agent: per-file match caps, a file
cap, line truncation, and a token budget measured over the rendered output
at 4 bytes per token. Anything omitted is counted in the final line.

<BudgetLab />

## Built in Blood

spoor is written 100% in [Blood](https://github.com/anomalyco/blood),
with zero custom C or Rust source files. Value structs,
compile-time derives, typed effects (`needs` / `provide`), and pinned Blood
packages (`regex`, `walk`, `watch`) keep the binary small and explicit.

```blood
namespace spoor.index

priv const BASE_MAGIC: [u8] = b"BGIDX002"
priv const FORMAT_VERSION: u32 = 2u32

@derive(Copy)
pub struct PostingRef {
    pub doc_freq: u32,
    pub is_bitset: bool,
    pub off: u64,
    pub byte_len: u64,
}
```

Every command in `src/main.blood` declares `needs { std.sys.Host }` and
wires live OS services (`std.os.Libc`, `daemon.SockTimeoutSys`,
`std.tasks.PoolTasks`) with `provide`, matching Blood's explicit capability
model.
