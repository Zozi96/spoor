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
   directory of `PATH` (never empty, `.`, or a relative path) that is neither
   inside the repository asked about nor inside the repository of the current
   folder. One in there, for example in a `bin/` that direnv put on `PATH`, is a
   program that the repository chose. The daemon takes `PATH` and its current
   folder from the client that started it, and checks each repository it is
   asked about. Never invoke bare `"git"`.
3. **No side effects, no network, and no repo-chosen programs.** Every call:
   - clears what git takes from the environment about one repository (the list
     of `git rev-parse --local-env-vars`, such as `GIT_DIR`, `GIT_INDEX_FILE`
     and `GIT_CONFIG_*`, which a git hook sets), the pathspec variables, and
     what names a program to run (`GIT_EXTERNAL_DIFF`, `GIT_SSH`,
     `GIT_SSH_COMMAND`, `GIT_PROXY_COMMAND`, `GIT_ASKPASS`, `GIT_PAGER`,
     `PAGER`);
   - sets `GIT_OPTIONAL_LOCKS=0`, `GIT_TERMINAL_PROMPT=0`,
     `GIT_NO_LAZY_FETCH=1`, `GIT_ALLOW_PROTOCOL=none` (for a git too old for
     the one before: a partial clone could otherwise fetch through the
     `uploadpack` or `sshCommand` of its own config), and `LC_ALL=C`;
   - passes `--no-pager --literal-pathspecs -c core.fsmonitor=false
     -c core.hooksPath=/dev/null -c core.pager=cat` (`core.hooksPath=NUL` on
     Windows).

   Working-tree diffs additionally pass `--no-ext-diff --no-textconv` and list
   all `filter.*` keys via `git config -z --name-only --get-regexp '^filter\.'`
   to neutralize `clean`, `smudge`, `process`, and `required` through empty
   `-c filter.<name>.clean=` / `.smudge=` / `.process=` and
   `-c filter.<name>.required=false` overrides (portable across POSIX and
   Windows, where empty environment variables are dropped). `-c` cuts a name at
   its first `=`, and takes no name that is not UTF-8, so with a filter of such
   a name the diff is not run and the answer says why. They also pass
   `--ignore-submodules=dirty`, because git would otherwise run `git status` in
   each submodule with the filters of the submodule's own config. `git log`
   always passes `--no-show-signature`.

   The few files that spoor reads itself, in a repository or its git folder,
   are read only if they are regular files, without following a link, and up to
   a limit of bytes.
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
  `diff.external`, `textconv`, `filter.*.clean`/`.process`, also with names that
  `-c` cannot express, `uploadpack` in a partial clone, `gpg.program` with
  `log.showSignature`, and `core.worktree`) and a `git` planted in the
  repository are tested in CI.
