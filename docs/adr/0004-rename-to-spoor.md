# 0004: Name the tool spoor

- **Status:** Accepted
- **Date:** 2026-12-24
- **Release:** v0.1.0 (versioning restarts for the new name, and the
  releases and tags made under the former name were removed, so the
  release history starts clean with spoor)
- **Amended 2026-12-29:** nothing made under the former name is migrated
  or recognized any more. The first releases moved an old index
  directory into place; that code was removed after v0.6.1.

## Context

The Blood language itself ships an official ripgrep-style searcher named
**bgrep** (`apps/bgrep` in anomalyco/blood, distributed via Homebrew as
`anomalyco/tap/bgrep`). This tool's former, grep-style name read as
bgrep's full name and was constantly at risk of being mistaken for the
official tool. The two tools are also different in kind — bgrep is a
scan-first `rg` replacement for humans; this tool is index-first and
built for coding agents — so a grep-style name described the product
badly.

## Decision

Name everything **spoor** (the track or scent an animal leaves; the tool
follows the trail through a codebase):

- Repository: `Zozi96/spoor`.
- Binary/CLI: `spoor`; Blood package name and namespaces `spoor.*`.
- Index directory: `<repo>/.spoor/`.
- Environment variables: `SPOOR_*`, with no aliases.
- MCP server name, plugin/skill names and paths, hooks, templates and
  the six agent integrations all use the name.
- Docs site: `zozi96.github.io/spoor/`.
- Brand assets made for the name (paw-print mark, dark background and
  brand red `#dc1f3a`).

## Consequences

Breaking change, released as spoor v0.1.0: scripts, environment
variables, index directories and agent integrations made under the
former name do not carry over. Run `spoor index` and `spoor setup` once;
`spoor doctor` verifies the result. GitHub redirects keep old repository
URLs working.
