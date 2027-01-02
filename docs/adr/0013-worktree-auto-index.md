# 0013: Automatic indexing of linked git worktrees

- **Status:** Accepted
- **Date:** 2027-01-01
- **Extends:** [0006-v03-architecture-and-roadmap.md](0006-v03-architecture-and-roadmap.md) (§7), [0007-hooks-that-do-not-decide.md](0007-hooks-that-do-not-decide.md)

## Context

[ADR-0006 §7](0006-v03-architecture-and-roadmap.md) states that spoor must never
auto-index silently on `SessionStart`. That rule protects repositories whose
owner has not opted into spoor.

Linked git worktrees created per task share the same repository and files as an
already-indexed main checkout, yet start with no **Index** of their own. Until
someone runs `spoor index`, every search falls back to scanning files and the
**Code Graph** is unavailable. With worktree **Indexes** now stored inside
each worktree's own git folder (`<gitdir>/spoor/`) on POSIX, indexing a linked
worktree writes nothing into the working tree and is removed automatically by
`git worktree remove`.

## Decision

Adopt **Option A (inherit, and say so)**: a linked git worktree may inherit the
permission to be indexed from its main checkout.

1. **Eligibility:** At `SessionStart` and MCP `initialize`, if the folder is a
   linked git worktree without an **Index**, spoor resolves `commondir` to the
   main `.git` directory and checks its parent directory (the main checkout).
   Auto-indexing starts only when:
   - the main checkout is not a bare repository (`commondir` basename is `.git`
     and `<common_dir>/config` does not set `bare = true`),
   - the main checkout already has an **Index** on disk,
   - the main checkout has not opted out of watching (`spoor index unwatch`),
   - the worktree has not had `spoor index drop` run (which leaves a `dropped`
     marker in `<gitdir>/spoor/` or its cache folder until an explicit
     `spoor index`), and
   - `SPOOR_WORKTREE_INDEX` is not set to `0`.
2. **Execution:** The daemon queues the build on its existing compaction worker
   pool (`COMPACT_WORKERS`) and runs **at most one** worktree build at a time so
   opening many worktrees never stalls hooks or starves active queries. While
   the build runs (marked by a `building` marker), searches and **Code Graph**
   calls fall back as usual and report `"the index of this worktree is being
   built"`. Once built, the daemon attaches the worktree subject to the normal
   `SPOOR_MAX_WATCHED_REPOS` LRU eviction policy.
3. **Transparency (not silent):** `SessionStart` emits a concise note:
   `"This worktree is being indexed, like its main checkout (\`spoor index drop\` to stop)."`
   Hooks remain informational and never decide or block (ADR-0007).
4. **No unsolicited indexing:** An ordinary repository, a bare repository, or a
   worktree whose main checkout has no **Index** (or is unwatched) is never
   indexed automatically.

## Consequences

- Agents opening a new worktree of an indexed repository get indexed searches
  and **Code Graph** answers within seconds without spending an extra turn.
- Running `spoor index drop` in a linked worktree leaves a `dropped` marker so
  future sessions respect the opt-out until the user runs `spoor index` again;
  `git worktree remove` deletes the entire `<gitdir>/spoor/` directory with
  the worktree.
- Because the daemon runs at most one inherited worktree build at a time and
  synchronizes per-repo actor startup, opening dozens of worktrees in sequence
  stays bounded and race-free.
