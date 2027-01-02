# 0002: Compact binary mmap Index and global per-user daemon

- **Status:** Accepted
- **Date:** 2026-12-23
- **Extends:** [0001-modular-layout.md](0001-modular-layout.md)

## Context

Under Blood 0.0.19 with SQLite (`bsqlite`) and single-threaded scanning, `spoor` trailed `microsoft/tgrep` heavily in both search latency and cold **Index** build time:

- Every indexed search ran a full walk+stat freshness sweep and opened SQLite, taking 166–639 ms on selective queries vs `tgrep-disk` 10–104 ms and `tgrep-serve` 5–62 ms.
- Cold **Index** build took 24.6 s (51k corpus) and 10.8 s (Django) vs `tgrep` 10.1 s and 2.7 s.
- `--scan` read files serially, trailing `rg` and GNU `grep` across every query.
- Queries with no usable **Required Text** (e.g. `[0-9]{4}`) always walked the filesystem even when an **Index** existed.

We want to match or beat both `tgrep-serve` and `tgrep-disk` (and accelerate `--scan` and cold builds) in 100% pure Blood upgraded to **0.0.21**, while preserving compact disk footprint, exact result parity, bounded **Budget** output, and killable MCP timeouts.

## Decision

### 1. Blood 0.0.21 and parallel SIMD search engine

Upgrade the pinned toolchain to Blood **0.0.21**, drop `bsqlite`, and add `watch` (`pkg/watch`).

- **Parallel search and stat:** Use `std.tasks.PoolTasks` for parallel `stat()` during indexing/reconciliation (`walked_parallel`) and parallel file verification during search (`carry_out`).
- **Zero-copy SIMD fast paths:** Classify buffers once (`FLAG_KNOWN`, `FLAG_BINARY`, `FLAG_ASCII`, `FLAG_UTF8`). Whole-buffer SIMD matching runs for safe **Query** patterns (falling back to line mode on `\r` boundaries or non-UTF-8 bytes so invalid UTF-8 decodes lossily to `U+FFFD`).
- **`-l` / `--files-with-matches`:** Early-exit on the first match per file and print plain paths without counts, `scope:` lines, or omitted notices; `--files-only` keeps its existing `path (N matches)` and **Budget**/scope contract.

### 2. Compact binary `mmap` Index (`base.bgi` + `delta.bgi`)

Replace SQLite with two immutable/append-style binary little-endian segment files under `<repo>/.spoor/`:

- **`base.bgi` (`BGIDX001` ... `BGIEND01`):** 96-byte header (including `binary_count` for O(1) `ruled_out` calculation and `header_hash`), canonical repo root, 32-byte O(1) file records, UTF-8 path arena, 257-entry first-byte trigram fanout table, 16-byte trigram directory (bit 31 selects dense bitset vs delta-varint postings), and postings blob.
- **Parallel builder (`src/index/builder.blood`):** Extracts trigrams into 256 shards using a bitmap `TrigramSet` and AVX2 ASCII lowercasing, sorts each shard with 16-bit counting sort, and encodes dense bitsets or delta-varints.
- **`delta.bgi` (`BGDEL001` ... `BGDEND01`):** Bound to `base.header_hash`, holding tombstones, newly added/changed file records, and overlay postings. Compacts into a fresh `base.bgi` when stale IDs exceed 15% or overlay files exceed 2,000.
- **Parent-index discovery & exact scope:** `find_index_root` walks upward from subdirectories and filters **Nomination** results by `rel_prefix` with matching display formatting (`format_display`). When a valid **Index** exists, the 2,000-file floor is skipped; broadened filters (`--hidden`, `--no-ignore`, `--include-noise`) explicitly degrade to **Scan** on stderr.
- **Zero-walk disk mode (`--no-daemon`):** Maps `base.bgi` + `delta.bgi` via `std.sys.Fs.mmap_ro_fd` without walking (including `all_live_mmap` for no-literal queries); `--fresh` forces a parallel walk+stat freshness check.
- **Trust boundary:** `src/index/disk.blood` rejects symlinked `.spoor/` dirs, non-regular or zero-byte segment files, hard-/sym-linked `delta.bgi`, mismatched repo roots, and unresolvable paths (`Fault.NoPath`).

### 3. Global per-user multi-repo daemon (`spoor.daemon`)

Add a single global daemon per user sharing one bounded RAM cache across attached repos:

- **Discovery & auth:** Unified Linux runtime directory (`$XDG_CACHE_HOME/spoor` → `$HOME/.cache/spoor`, stopping alternation with `$XDG_RUNTIME_DIR/spoor`; per-user `/tmp/spoor-runtime-<user>` fallback on Linux and macOS instead of shared `/tmp/spoor-runtime`). `SPOOR_RUNTIME_DIR` overrides it (`0700` on Unix). `daemon.info` (`0600` on Unix) stores version, PID, loopback TCP port (`127.0.0.1:0`), 256-bit random token, and cache cap. Every RPC validates the token in constant time (`STATUS_REFUSED` on mismatch) over a single-buffer length-prefixed binary frame with `TCP_NODELAY`.
- **Dynamic per-repo actors & compaction pool:** A registry actor spawns one `per_repo_actor` per attached repository (each owning its `ReadMap`, `IndexStamp`, `LiveOverlay`, `path_to_id`, and dedicated `watch.Watch` with `coalesce_ms: 0u64, gitignore: true`), eliminating cross-repo head-of-line blocking. `OP_PING` reads a shared summary map lock-free (carrying `watcher_healthy`, `watch_errors`, `cache_root`, `cache_override`, and `runtime_dir`), and a 2-worker background compaction pool runs segment compaction off the repo actor (with detach/unwatch/flush/shutdown waiting cleanly).
- **Synchronous watcher drain & auto-recovery:** Every `OP_SEARCH` drains queued `pkg/watch` events synchronously without waiting (immediate on Linux `inotify`; on macOS `FSEvents`, events can arrive shortly after a write; reconciling on overflow or `.gitignore` changes), skips unchanged entries, and filters noise directories (`obj`, `.pytest_cache`, `.mypy_cache`, `.ruff_cache`, and non-`src` `bin`) before directory reconcile. Dead watcher streams reopen with exponential backoff (`2 s..60 s`) plus fallback reconcile every `2 s` and report degraded status (`watcher_healthy: false`, `watch_errors`). `OP_RELOAD` and `index watch` reconcile on attach (`skip_reconcile: false`) to close index-build edit races. Dirty overlays auto-persist atomically to `delta.bgi` after 2 s or 100 edits, and on detach/shutdown, with exponential backoff (`2 s..300 s`) on persist/compaction failures.
- **Persistent watched registry, LRU cap & local log:** `watched.tsv` (`0600`) in `runtime_dir()` persists pinned watched repos; startup restores valid entries asynchronously (pruning missing or unwatched roots) and `spoor uninstall` removes `watched.tsv`, `daemon.log`, and `daemon.log.1`. `SPOOR_MAX_WATCHED_REPOS` (default `16`, `0` = unlimited) LRU-evicts the oldest pinned repo without writing `nowatch` or removing it from `watched.tsv`. `daemon.log` (`0600`, rotating to `daemon.log.1` at `1 MiB`) records bounded lifecycle and error events surfaced by `spoor doctor` and `spoor daemon status`.
- **Shared 16-shard slab LRU cache (`GlobalCache`):** Bounded to `256 MiB` by default (`--cache-mb` / `SPOOR_CACHE_MB`), storing non-linear `Vec<u8>` bytes in intrusive doubly-linked shard slabs. `search_cached` searches cached bytes in place under a 1/16th shard mutex with zero `memcpy` and O(1) tail eviction. No-literal queries enumerate all live non-binary indexed files and **Scan** directly from RAM without walking.
- **Idle eviction & lifecycle:** Unwatched repos detach after `SPOOR_REPO_IDLE_S` (default 1,800 s); watched repos stay pinned (up to `SPOOR_MAX_WATCHED_REPOS`). The daemon self-exits after `SPOOR_DAEMON_IDLE_S` (default 900 s) with zero attached repos, and within seconds, whatever it watches, when `daemon.info` is gone or holds another daemon's token, since no client can find it then. Version-mismatch restarts poll shutdown up to `3 s` (also stopping any legacy Linux `$XDG_RUNTIME_DIR/spoor` daemon), and `install.sh` stops existing daemons before replacing and restarting. `spoor index` reloads/attaches the repo; `spoor drop` detaches (`flush=0`) before removing `.spoor/`; `spoor daemon start [--cache-mb N] | stop | status` manages the process explicitly. Detached spawns use `stdin/stdout/stderr: .Null` so killing a client or MCP server never blocks on inherited pipes.
- **Fast single-RTT client path & MCP warm-up:** `try_search` and `try_nominate` connect directly from cached `daemon.info` without an extra `OP_PING`, invoking lock-guarded `ensure_running` only when `daemon.info` is missing, stale, or mismatched. MCP `initialize` triggers a non-blocking daemon warm-up for indexed watched workspaces (`rootPath`, `rootUri`, `workspaceFolders`, `cwd`) without ever auto-indexing.

### 4. Hybrid MCP timeout protection

`spoor mcp` keeps its killable `mcp-worker` subprocess:

- When `!query.uses_pike(q)` (linear flat DFA), `mcp-worker` delegates full search to the daemon for low-latency RAM execution.
- When `query.uses_pike(q)` (potentially expensive PikeVM patterns), the daemon only nominates paths (`nominate_only=1`) and `mcp-worker` verifies the regex locally so `--timeout` aborts cleanly.

### 5. Updated module DAG

Extending ADR-0001 while keeping dependencies strictly acyclic:

- `main` -> `cli`, `mcp`, `daemon`
- `cli` -> `budget`, `search`, `query`, `index`, `files`, `uninstall`, `daemon`
- `mcp` -> `budget`, `search`, `query`, `index`, `daemon`
- `daemon` -> `search`, `query`, `index`, `files`
- `budget` -> `search`
- `search` -> `query`, `index`, `files`
- `index` -> `files`

## Consequences

- `package.blood` declares `ffi: Ffi { symbols: ["malloc_trim", "mallopt", "setsockopt"] }`: `setsockopt` for socket timeouts, and so that Blood's built-in `std.os.Libc` service can be provided for `std.os.stream_options` (`TCP_NODELAY`) and `watch.Watch.next_batch`; on Linux only, `mallopt`, so that glibc opens the heap of each worker at once in `spoor index` and keeps less of the freed memory in the daemon, and `malloc_trim`, with which the daemon gives back the rest in a quiet moment. There is no custom C or Rust code.
- Cold **Index** builds, on-disk **Index** size, `--no-daemon` disk queries, and daemon RAM queries all improve dramatically over SQLite while keeping exact result parity with `--scan`.
- Users can opt out of the daemon per invocation (`--no-daemon`) or force disk freshness checks (`--fresh`).
- See [BENCHMARKS.md](../../BENCHMARKS.md) for measured numbers on the 51k synthetic and Django corpora.
