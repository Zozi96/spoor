# 0012: Optional sandboxed `git` helper

- **Status:** Accepted
- **Date:** 2027-01-01
- **Extends:** [0006-v03-architecture-and-roadmap.md](0006-v03-architecture-and-roadmap.md) (§6)

## Context

spoor previously never ran `git`. Yet [ADR-0006](0006-v03-architecture-and-roadmap.md)
specifies `git diff` as a source for `changes symbols` and `impact --changed`.
Without `git`, the daemon **Journal** sees only what changed after the daemon
started watching, so work committed earlier on a branch appears empty with
`complete=true`. Git history also holds co-change pairs that the **Code Graph**
cannot infer from syntax alone.

Three options were considered:

- **A. Optional sandboxed `git` helper (chosen).** spoor stays a single binary
  that requires nothing. When `git` is installed, spoor can answer questions
  only `git` knows; without `git`, or outside a repository, it says so.
- **B. Never run `git`.** Remove the `git diff` promises from ADR-0006 and leave
  branch comparisons and co-change history out.
- **C. Parse `.git` directly in Blood.** Reimplementing loose objects, packed
  deltas, zlib, `commit-graph`, alternates, partial clones, and reftables is
  disproportionate maintenance cost.

## Decision

Adopt **Option A**, governed by eight rules enforced in `src/git/`:

1. **One module.** `src/git/` is the only place in spoor that spawns `git`.
   Every other module asks `spoor.git` for parsed data.
2. **Which `git`.** Use only the first executable `git` found in an absolute
   directory of `PATH` (never empty, `.`, a relative path, or inside the
   current folder or repository). Never invoke bare `"git"`.
3. **No side effects, no network, and no repo-chosen programs.** Every call
   scrubs inherited `GIT_DIR`, `GIT_WORK_TREE`, `GIT_INDEX_FILE`,
   `GIT_EXTERNAL_DIFF`, `GIT_COMMON_DIR`, `GIT_OBJECT_DIRECTORY`,
   `GIT_ALTERNATE_OBJECT_DIRECTORIES`, `GIT_CONFIG_PARAMETERS`,
   `GIT_CONFIG_COUNT`, `GIT_CONFIG_KEY_*`, `GIT_CONFIG_VALUE_*`, `GIT_SSH`,
   `GIT_SSH_COMMAND`, `GIT_PAGER`, and `PAGER`; sets `GIT_OPTIONAL_LOCKS=0`,
   `GIT_TERMINAL_PROMPT=0`, `GIT_NO_LAZY_FETCH=1`, and `LC_ALL=C`; and passes
   `--no-pager -c core.fsmonitor=false -c core.hooksPath=/dev/null -c core.pager=cat`
   (`core.hooksPath=NUL` on Windows). Working-tree diffs additionally pass
   `--no-ext-diff --no-textconv` and list all `filter.*` keys via
   `git config -z --name-only --get-regexp '^filter\.'` to neutralize `clean`,
   `smudge`, `process`, and `required` through empty `-c filter.<name>.clean=` /
   `.smudge=` / `.process=` and `-c filter.<name>.required=false` overrides
   (portable across POSIX and Windows, where empty environment variables are
   dropped). `git log` always passes `--no-show-signature`.
4. **Trust.** Always invoke `git -C <root>` (never `--git-dir`) so git keeps
   its own `safe.directory` ownership check and surfaces any refusal message.
   Verify that canonical `git rev-parse --show-toplevel` matches the nearest
   ancestor directory containing `.git`, refusing repositories whose
   `core.worktree` points elsewhere.
5. **Names are data.** Resolve user-supplied references once through
   `git rev-parse --verify --end-of-options <ref>^{commit}` and pass only the
   validated 40- or 64-character lowercase hex commit hash to later commands.
   Read paths with `-z` and pass `--` before path arguments.
6. **Limits.** Enforce a per-call timeout (5 s for interactive requests, 30 s
   for background history reads) and an output byte cap; kill the child
   immediately if either limit is exceeded.
7. **Never in hooks.** Agent hooks must return in milliseconds and never call
   `spoor.git`.
8. **Honest answers.** Missing `git`, shallow clones, unrelated histories,
   `safe.directory` refusals, `core.worktree` redirects, timeouts, and output
   caps return explicit messages explaining what is missing or refused—never a
   silent empty list.

## Consequences

- `spoor doctor` reports the resolved `git` path and version (or `not found`).
- Everything that worked without `git` continues to work identically when `git`
  is absent from `PATH`.
- Hostile repository configs (`core.fsmonitor`, `core.pager`, `core.hooksPath`,
  `diff.external`, `textconv`, `filter.*.clean`/`.process`, `gpg.program` with
  `log.showSignature`, and `core.worktree`) are tested in CI.
