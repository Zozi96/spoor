---
sidebar_position: 2
description: "spoor's current limits, stated upfront: Blood pre-alpha pin, platform coverage, no AST or PCRE, regex caps, and when the index cannot help."
---

# Status and current limits

Read this before adopting. These limits are also stated in the repo
README, upfront, on purpose.

- **Blood 0.0.30 is pre-alpha.** spoor is written 100% in
  [Blood](https://github.com/anomalyco/blood), a young pre-alpha language
  whose compiler and standard library evolve rapidly. spoor pins
  Blood **0.0.30** strictly; newer Blood releases may break source builds
  until updated. Use the prebuilt binary installer if you do not plan to
  build from source.
- **Platform and CI coverage.** Prebuilt binaries and CI cover Linux
  x86-64 / arm64, macOS arm64 and Windows x64, which uses Blood's
  experimental Windows target. Blood has no target for Intel macOS or
  Windows arm64, so spoor has no release for them.
- **Lexical, not AST, and not a full `rg` replacement.** Definitions and
  the code graph are read from the text, without a parser or LSP, and
  every graph edge states its confidence. 20 languages have patterns of
  their own, plus Vue, Svelte and Astro components; others get a generic
  one, marked as low confidence. The graph does not see plain command
  calls in Shell and PowerShell. In searches there is no
  replacement output (`--replace`), inverted matches (`-v`) or PCRE
  lookaround/backreferences. The regex cap is 4,096 bytes and the `-F`
  literal cap is 1 MiB. Agent hooks pass `grep`/`rg` commands without
  an equivalent through untouched.
- **Index, freshness, and cache boundaries.** Without an index, every
  search scans; agent hooks stay inactive in unindexed repos below 500
  examinable files. Once indexed, the index is used at any size.
  Freshness relies on mtime + size, so an edit that preserves both
  needs `spoor index --rebuild`. The index covers hidden files, but
  `--no-ignore`, `--include-noise` and queries without required text
  fall back to a scan and say so on stderr. Naming a folder that the
  parent Index leaves out (ignore rules or noise) reads that folder
  directly and says why instead of returning empty results; Code Graph
  only modes report that the folder is not in the graph. Nested linked
  git worktrees are skipped as noise (unless `--include-noise` is passed),
  and upward Index lookup stops at a linked worktree so it never reuses
  the main checkout's Index; submodules and nested clones keep their
  existing behavior. The daemon's
  LRU cache skips individual files larger than 4 MiB.
- **Optional `git` helper.** spoor remains a single binary that needs
  nothing installed. When `git` is present in an absolute directory of
  `PATH`, spoor may run it in read-only, sandboxed mode (`src/git/`) for
  explicit branch comparisons and background history signals—never in
  hooks, never reading repo-chosen programs (`core.fsmonitor`, hooks,
  pagers, filters, `textconv`, `diff.external`, `gpg.program`), never
  accessing the network (`GIT_NO_LAZY_FETCH=1`, `GIT_ALLOW_PROTOCOL=none`),
  never the `git` that a repository brings along, and refusing
  `core.worktree` redirects. Without `git`, in shallow clones, or on
  timeouts, spoor reports what is missing explicitly.
- **Fast-moving agent schemas.** External coding-agent hook and plugin
  formats change quickly; run `spoor doctor` anytime to verify
  installed integrations.
