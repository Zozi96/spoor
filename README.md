<p>
<a href="https://getspoor.dev/">
<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/hero-dark.svg">
  <img src="docs/assets/hero-light.svg" alt="spoor: code search your agent can afford. A bloodhound in a red deerstalker follows a trail of paw prints across a field of 2,502 files, straight to the two that match." width="100%">
</picture>
</a>
</p>

<div align="center">

**Indexed code search, a zero-token Code Graph and safe Structured Edits for coding agents.**<br>
One binary, written in [Blood](https://github.com/anomalyco/blood).

<p>
  <a href="#mcp"><img src="https://img.shields.io/badge/MCP-7%20tools-dc1f3a?style=flat-square&labelColor=1a1717" alt="7 MCP tools"></a>
  <a href="#agent-integrations"><img src="https://img.shields.io/badge/agents-12%20native-dc1f3a?style=flat-square&labelColor=1a1717" alt="12 native coding agents"></a>
  <a href="#status--current-limits"><img src="https://img.shields.io/badge/platforms-macOS%20arm64%20%7C%20Linux%20x64%2Farm64%20%7C%20Windows%20x64-dc1f3a?style=flat-square&labelColor=1a1717" alt="macOS arm64, Linux x64 and arm64, Windows x64"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-dc1f3a?style=flat-square&labelColor=1a1717" alt="MIT License"></a>
</p>

[Why spoor](#why-spoor) &nbsp;·&nbsp; [Install](#install) &nbsp;·&nbsp; [Agents](#agent-integrations) &nbsp;·&nbsp; [Benchmarks](#benchmarks) &nbsp;·&nbsp; [Architecture](#architecture) &nbsp;·&nbsp; [CLI](#usage) &nbsp;·&nbsp; [MCP](#mcp) &nbsp;·&nbsp; [Limits](#status--current-limits) &nbsp;·&nbsp; [Docs site](https://getspoor.dev/)

</div>

## Why spoor?

Agents search, navigate and edit code constantly, and pay twice: in time when tools re-scan the tree, and in context window when matches or whole files arrive unbounded.

One call answers what usually takes an agent a search and several file reads. This is Django, with lines left out at each `...`:

```console
$ spoor explore parse_datetime
graph explore parse_datetime
definitions (1):
  django/utils/dateparse.py:104 function parse_datetime exported
callees (6):
  -> django/utils/timezone.py:33 get_fixed_timezone [import_resolved]
  ...
callers (4):
  ...
  <- django/db/models/fields/__init__.py:1622 DateTimeField.to_python [import_resolved]: ...
  <- django/forms/fields.py:557 DateTimeField.to_python [import_resolved]: ...
  ...
sources (current verbatim on-disk code; no need to re-read shown lines with Read):
--- django/utils/dateparse.py:L104-L129 (focal: function parse_datetime)
104	def parse_datetime(value):
105	    """Parse a string and return a datetime.datetime.
...
--- django/utils/timezone.py:L33-L40 (callee: function get_fixed_timezone)
...
```

| What you get | How it works |
|---|---|
| **Search from an index** | Trigrams nominate candidate files; every match is then verified against live content. |
| **Results that stay fresh** | One daemon per user watches your repos and applies queued file events before each query. |
| **Output that fits** | Definitions first, per-file caps, and a token budget. Whatever is left out is counted, and a cursor continues from there. |
| **Memory of what was sent** | Lines your agent already has in context come back as short references instead of being repeated. |
| **A code graph for zero tokens** | Callers, callees, impact, import cycles and dead code, with a stated confidence on every edge. |
| **Edits with a safety net** | Multi-file renames and replacements start as a dry-run diff, apply atomically and roll back on failure. |

## Install

```sh
# macOS (arm64) / Linux (x86-64, arm64)
curl --proto '=https' --tlsv1.2 -fsSL https://raw.githubusercontent.com/Zozi96/spoor/main/install.sh | sh
```

```powershell
# Windows (x64, PowerShell 5.1+ / pwsh)
irm https://raw.githubusercontent.com/Zozi96/spoor/main/install.ps1 | iex
```

Then index a repository once and search it:

```sh
spoor index ~/code/my-repo
spoor search 'fn handle_request' ~/code/my-repo
spoor doctor      # checks the binary, the daemon and your agents
```

The installer verifies the release's SHA-256 checksum, runs `spoor setup` for the agents it finds and starts the background daemon. Later, `spoor upgrade` updates it and `spoor uninstall` removes it. To pick a version or folder, skip setup or the daemon, or build from source, see the [install guide](https://getspoor.dev/docs/install). For cloud and disposable agent sessions (Claude Code on the web, Copilot, Codex Cloud, Cursor, Dev Containers, GitHub Actions), see the [cloud guide](https://getspoor.dev/docs/cloud).

> [!WARNING]
> **Pre-alpha foundations, stated upfront.** spoor is pinned to Blood `0.0.30`, a young language that changes fast. It reads code as text, without an AST or LSP. Read [status and current limits](#status--current-limits) before adopting it.

## Agent integrations

```sh
spoor setup       # detect and configure every installed agent (undo with: spoor setup remove)
spoor doctor      # verify the binary, the daemon and each recorded config
```

| Agents | Connect through |
|---|---|
| **Claude Code**, **Codex**, **Antigravity**, **OpenCode**, **Grok Build**, **Hermes Agent**, **Factory Droid** | MCP, hooks or a plugin, and a skill |
| **Gemini CLI**, **GitHub Copilot**, **Devin** (formerly Windsurf), **Kiro**, **Qwen Code** | MCP |

Or install it from the agent's own marketplace, instead of `spoor setup`:

```sh
claude plugin marketplace add Zozi96/spoor && claude plugin install spoor@spoor
codex plugin marketplace add Zozi96/spoor && codex plugin add spoor@spoor
npx skills add Zozi96/spoor      # the skill alone
```

Hooks send `grep`, `rg` and `find` calls to the index when spoor finds what they would find. They never block or approve an edit, and never index a repository on their own. Two agents need a step from you:

- **Claude Code** asks before each spoor call, and the hook leaves searches with `Grep`, until you allow the tools. In a terminal, `spoor setup` asks whether to allow the five that only read; `spoor setup --agent claude --allow-tools` does it without asking. `Read(...)` deny rules do not apply to MCP tools, so spoor could then read a file they protect.
- **Codex** runs new hooks only after you approve them in `/hooks`.

Guides: [what each integration installs](docs/integrations/README.md) · [let your agent do the setup](docs/integrations/agent-setup.md) · [manual setup](docs/integrations/manual-setup.md)

## Benchmarks

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/benchmarks-dark.svg">
  <img src="docs/assets/benchmarks-light.svg" alt="Search times of eight tools on Django and on 51,008 generated files, one dot per query. spoor answers in 3 to 10 ms on Django and 2 to 79 ms on 51,008 files, 17.7 to 252 times faster than ripgrep. Its index is 9.3 times smaller than that of tgrep." width="100%">
</picture>

| | spoor | ripgrep | tgrep¹ |
|---|---:|---:|---:|
| Rare name, Django (7,109 files) | **3.2 ms** | 198.3 ms | 11.1 ms |
| Common text, 51,008 generated files | **79.2 ms** | 1,415.4 ms | 1,876.6 ms |
| First index of Django | **621.6 ms** | no index | 1.96 s |
| Index size of Django | **12.4 MB**, code graph included | no index | 43.4 MB |

¹ [tgrep](https://github.com/microsoft/tgrep) prints every matching line instead of file names, so its search times are not like for like.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/bench-tokens-dark.svg">
  <img src="docs/assets/bench-tokens-light.svg" alt="Tokens an agent reads per question, spoor against rg -n. Find a definition: 74 against 52,668. Explain a symbol: 533 against 52,668. Three searches at once: 1,928 against 53,557. Find the callers: 1,078 against 6,935. A rare name: 202 against 110. spoor puts 98 to 100% of definitions in the first page, against 21 to 60% in plain file order." width="100%">
</picture>

spoor answers with the definition, `rg -n` with every line that has the word.

<details>
<summary><strong>Real projects, code graphs and rivals</strong></summary>

<br>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/bench-projects-dark.svg">
  <img src="docs/assets/bench-projects-light.svg" alt="spoor on 14 open-source projects, from Bash-it with 503 files to LLVM with 196,154. A search for a rare name takes 3 to 47 ms at every size. The first index takes 109 ms for Bash-it, 26.4 s for the Linux kernel and 33.1 s for LLVM." width="100%">
</picture>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/bench-graph-dark.svg">
  <img src="docs/assets/bench-graph-light.svg" alt="Code graphs of Django. spoor builds in 622 ms, CodeGraph in 134 s and Graphify in 174 s. On disk they take 12.4, 185.9 and 176.5 MB. The impact of QuerySet costs 1,445 tokens to read with spoor, 417,711 with CodeGraph and 16,645 with Graphify. spoor is also the fastest on impact, explore and callers." width="100%">
</picture>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/bench-rivals-dark.svg">
  <img src="docs/assets/bench-rivals-light.svg" alt="Cold build, disk footprint and warm query latency of spoor against CodeGraph, codebase-memory-mcp, Semble, Serena and LSP on Django, Hugo, TypeORM and Ruff. spoor builds in 531 ms to 2.29 s against 758 ms to 112.2 s for rivals, takes 3.9 MB to 16.9 MB on disk against 46 MB to 330 MB for the index-based rivals, and answers warm queries in 0.47 ms to 2.87 ms against 0.13 ms to 2.63 s for rivals." width="100%">
</picture>

</details>

**In an agent's hands** the gain is smaller. On 12 held-out exploration tasks, run three times each, Claude Code answered all 36 correctly with spoor, with [CodeGraph](https://www.npmjs.com/package/@colbymchenry/codegraph) and with its built-in tools alone. spoor cost 17% less than CodeGraph; its 7% saving over the built-in tools is within the margin of error. It met 13 of the 15 checks set beforehand, so the test as a whole [was not passed](BENCHMARKS.md#held-out-benchmark-status-adr-0010-phase-1-44).

**Another tool is the better choice** for:

- **One search in a repository you will not visit again.** Without an index spoor reads every file, and is about as fast as ripgrep.
- **A rare name, when all you want is the line.** `rg -n` spends 110 tokens where spoor spends 202.
- **A regex without three fixed characters in a row.** The index cannot help: `^[A-Za-z_]+::[A-Za-z_]+\(` takes 28.6 s on LLVM.

Times vary between machines; compare tools inside one run. Explore the numbers on the [benchmarks page](https://getspoor.dev/docs/benchmarks). [BENCHMARKS.md](BENCHMARKS.md) has the methods, raw results and scripts.

## Architecture

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/architecture-dark.svg">
  <img src="docs/assets/architecture-light.svg" alt="A query travels from your agent through the CLI or MCP server, the global daemon and the mmap index to verification and the token budget. The index lives in the repository under .spoor/ as base.bgi, delta.bgi, graph.bgi and graph_delta.bgi." width="100%">
</picture>

**The index stores facts, never verdicts.** It only nominates files; what you read is always checked against the file on disk. When spoor cannot use the index it falls back to a scan and says why on `stderr`.

The index and the code graph live in `<repo>/.spoor/`, which ignores itself in git. The daemon watches the 16 indexed repos you used last (`SPOOR_MAX_WATCHED_REPOS` changes that), and `spoor index unwatch` opts one out. More in [how it works](https://getspoor.dev/docs/how-it-works).

## Usage

```sh
# Search and read
spoor search 'fn \w+_handler' .                 # regex, best matches first
spoor search -F 'main(' . -g '*.py' -C 2        # literal, filtered by path, with context
spoor files handler -t ts                       # find files by name
spoor read src/app.py parse_config              # one definition instead of the whole file

# Navigate
spoor explore QuerySet                          # code, callers and callees in one answer
spoor def parse_config                          # also: spoor refs parse_config
spoor graph callers parse_config                # also: callees, path, deps, dead, arch
spoor graph impact --changed                    # what your changes can reach
spoor changes dangling                          # uses of what was renamed or deleted

# Edit
spoor edit rename old_name new_name             # shows a diff; --apply writes it
spoor edit replace 'foo' 'bar' -F -g '*.py'     # same

# Maintain
spoor status                                    # index, code graph, daemon and changes
spoor index status                              # also: watch, unwatch, drop
```

Search output stays within 2,000 tokens unless you pass `--budget N`. `--json` gives versioned JSON. `spoor <command> --help` lists every option, and the [command reference](https://getspoor.dev/docs/commands) adds exit codes and environment variables.

### MCP

`spoor setup` registers the server with your agents. For any other MCP host:

```json
{ "mcpServers": { "spoor": { "command": "spoor", "args": ["mcp"] } } }
```

| Tool | What it does |
|---|---|
| `search_code` | Regex, literal, boolean and proximity search within a token budget |
| `find_files` | File names, paths and globs straight from daemon memory |
| `read_code` | One definition, a line window or an outline, instead of a whole file |
| `graph` | Definitions, references, callers, impact, dependencies, dead code, architecture map |
| `workspace_changes` | What changed, which symbols moved, and what now dangles |
| `edit_code` | Rename, replace, edit or insert; edits of several files start as a dry-run diff |
| `index_manage` | Status, build, watch, unwatch and drop |

A search that takes longer than 10 seconds is stopped and returned as an error; raise the limit with `"args": ["mcp", "--timeout", "30"]`. Parameters, session memory and timeouts are in the [MCP guide](https://getspoor.dev/docs/mcp).

<a id="status--current-limits"></a>

## Status and current limits

- **Blood is pre-alpha.** spoor pins Blood **0.0.30**, and a newer one may not build it. This matters only if you build from source.
- **Platforms:** Linux x86-64 and arm64, macOS arm64, and Windows x64, which uses Blood's experimental Windows target. There is no build for Intel Macs or Windows on arm64, because Blood has none.
- **Lexical, not semantic.** Definitions and the code graph are read from the text. 20 languages have patterns of their own, plus Vue, Svelte and Astro components; others get a generic one, marked as low confidence. The graph does not see plain command calls in Shell and PowerShell.
- **Not a full `rg` replacement.** No lookaround or backreferences, inverted matches (`-v`), replacement output or compressed files. A regex can have up to 4,096 bytes.
- **Freshness goes by modification time and size.** An edit that preserves both needs `spoor index --rebuild`. On macOS, file events can arrive shortly after a write.
- **Some searches always scan:** those with `--no-ignore` or `--include-noise`, and patterns without three fixed characters in a row.
- **Agent hook formats change quickly.** `spoor doctor` checks the installed integrations.

## Contributing

<img src="docs/assets/mascot-lost.svg" alt="" width="130" align="right">

spoor is a personal project by [Zozi](https://github.com/Zozi96), written in [Blood](https://github.com/anomalyco/blood) with no custom C or Rust. Try it with your agent, open an [issue](https://github.com/Zozi96/spoor/issues) when something confuses it (or you), or send a PR: [CONTRIBUTING.md](CONTRIBUTING.md) covers the build and the tests.

[Docs site](https://getspoor.dev/) · [Changelog](CHANGELOG.md) · [Glossary](GLOSSARY.md) · [Design decisions](docs/adr/) · [Skill evals](evals/README.md) · [Mascot](https://getspoor.dev/docs/mascot)

MIT licensed. See [LICENSE](LICENSE).
