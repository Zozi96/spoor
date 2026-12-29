# 0010: Strategy to beat CodeGraph across every axis

- **Status:** Implemented (Phases 0–5 closed; `impact` gap of [#49](https://github.com/Zozi96/spoor/issues/49) closed without meeting its gate)
- **Date:** 2026-12-26
- **Amended:** [Phase 1 gate](#amended-phase-1-gate-2026-12-27): its goal on 2026-12-27, [its statistic](#second-amendment-the-statistic-not-the-limits-2026-12-28) on 2026-12-28, and [its closure](#third-amendment-phase-1-closure-and-retirement-of-the-conjunctive-gate-2026-12-28) on 2026-12-28. Phase 2 gate: [its result, closure and next limits](#fourth-amendment-phase-2-result-and-closure-of-49-2026-12-29) on 2026-12-29
- **Extends:** [0006-v03-architecture-and-roadmap.md](0006-v03-architecture-and-roadmap.md), [0007-hooks-that-do-not-decide.md](0007-hooks-that-do-not-decide.md), [0008-safety-net-roadmap.md](0008-safety-net-roadmap.md), [0009-v04-proof-and-adoption-roadmap.md](0009-v04-proof-and-adoption-roadmap.md)
- **Tracking:** [#42](https://github.com/Zozi96/spoor/issues/42) (Phases 0–5: [#43](https://github.com/Zozi96/spoor/issues/43), [#44](https://github.com/Zozi96/spoor/issues/44), [#45](https://github.com/Zozi96/spoor/issues/45), [#46](https://github.com/Zozi96/spoor/issues/46), [#47](https://github.com/Zozi96/spoor/issues/47), [#48](https://github.com/Zozi96/spoor/issues/48))

> **Reopened / preserved prior decisions**
>
> - _Reopens [ADR-0009](0009-v04-proof-and-adoption-roadmap.md) §4's MCP surface freeze_, because `#40` showed Turn-1 `ToolSearch` and per-turn schema overhead (`+62.1%` median `cache_read`) directly cause `spoor` to lose agent-loop turns and cost on 2.4k–5.5k-file repositories. Phase 1 permits `_meta: { "anthropic/alwaysLoad": true }` (plus `"alwaysLoad": true` in `.mcp.json`) and evaluating a compact default MCP profile (eager `explore` + `search_code` with remaining polymorphic tools deferred or selectable) while keeping all 7 existing tools available.
> - _Adds an opt-in `UserPromptSubmit` context hook in Phase 4 while strictly keeping [ADR-0007](0007-hooks-that-do-not-decide.md) §1:_ hooks inform only, never block or deny, and exit 0 silently when unindexed or irrelevant.
> - _Preserves [ADR-0008](0008-safety-net-roadmap.md) §6:_ no tree-sitter, no embedded language server, no external SQLite/AST store, no vector embeddings, single native Blood binary, and strictly zero telemetry.

## Context

Three empirical artifacts now establish exactly where `spoor` dominates the field and where `CodeGraph` (`colbymchenry/codegraph`, audited directly at `v1.6.7`) currently outperforms it:

1. **Large-repo agent-loop benchmark (`#40`, [BENCHMARKS.md](../../BENCHMARKS.md)):** across 20 deterministic paired tasks on `django` (5,575 files), `hugo` (2,428), `typeorm` (3,816), and `ruff` (9,343), `spoor` beat `stock` Claude Code on regraded accuracy (`80.0%` vs `75.0%`, `+5.0 pp`) and swept the largest repository (`ruff`: `5/5` turn wins, `51 -> 31`, `−39.2%`; median USD `−13.0%`; accuracy `60% -> 80%`). Across all 20 tasks, however, `spoor` missed ADR-0009's bar (**FAIL**): total cost `$3.0205 -> $3.2492` (`+7.6%`, median `$0.1302 -> $0.1477`, `+13.4%`), total turns `135 -> 167` (`+23.7%`, median `6.0 -> 7.5`, `+25.0%`), and median `cache_read` `+62.1%`.
2. **Non-LLM rival benchmarks (`#41`, [BENCHMARKS.md](../../BENCHMARKS.md)):** across the same 4 corpora against `codebase-memory-mcp 0.13.0`, `Semble 0.9.2`, `Serena 2.1.0`, and stdio LSPs (`pyright`, `gopls`, `tsls`, `rust-analyzer`), `spoor` dominated cold **Index** + **Code Graph** builds (`227–847 ms`, `38×–61×` faster than `codebase-memory-mcp`), disk footprint (`3.9–17.0 MB`, `15×–19×` smaller, zero repo-tree writes), warm text search (`3.0–6.7 ms`, `16/16` hits), and warm `explore` (`2.2–4.9 ms`). It lost on two warm `def` queries (`typeorm def DataSource`: `37.7 ms` vs `15.7 ms` `codebase-memory-mcp` / `2.8 ms` `tsls`; `ruff def check_path`: `17.5 ms` vs `15.1 ms`) and emitted larger replies (`177–649 tok` vs `51–215 tok`) because `symbol_reply` (`src/mcp/worker.blood`) and `src/define/define.blood` still run trigram **Nomination** + file reads instead of reading the daemon's in-RAM `GraphSnapshot`.
3. **Architectural audit of `CodeGraph v1.6.7`:**

| Axis | `spoor` (today) | `CodeGraph v1.6.7` | Current edge |
|---|---|---|---|
| Cold build (Django 6.0 / 51k synth) | **467.5 ms** / **1.5 s** | 77–134 s / 2,390 s | `spoor` (`125×–1,600×`) |
| Disk footprint & repo hygiene | **12.9 MB** in `~/.cache/spoor/`, clean repo | 185.9 MB in-repo `.codegraph/` | `spoor` (`15×`, clean repo) |
| Warm graph latency (Django) | **2.2–8.7 ms** (`explore` / `callers`) | 579–750 ms (`4,016 ms` on 51k) | `spoor` (`50×–200×`) |
| Full regex/text/string/config search | **3.0–6.7 ms**, `1.000` recall | Unsupported (`0.318` MCP / `0.045` CLI `refs`) | `spoor` |
| Write-side safety (**Structured Edits**, **Dangling References**) | Built-in (`edit_code`, `workspace_changes`) | Read-only | `spoor` |
| Runtime & telemetry | Single ~6 MB Blood binary, **zero telemetry** | Node.js + SQLite + tree-sitter; telemetry opt-out | `spoor` |
| Turn-1 MCP bootstrap | 7 tools (`7,051 B`), no `alwaysLoad` → Turn-1 `ToolSearch` | 1 default eager tool (`explore`), `anthropic/alwaysLoad: true` | `CodeGraph` |
| Agent-loop turns on exploration | Metadata-only `explore` (`330–2,196 B`) → 8–15 `Read` turns | One-shot verbatim source (`<n>\t<line>`, 13–24 kB) → 1–2 turns | `CodeGraph` |
| Multi-turn residual context occupancy | Daemon **Session** tracks **In Context** lines | Admits **`+80%`** higher residual context (`67k` vs `18k tok`) | `spoor` (untapped in `explore`) |
| Warm `def` / `callers` uniformity | `17.5–37.7 ms` on `def` (bypasses `GraphSnapshot`) | `579+ ms` (SQLite), but `codebase-memory-mcp` hits `13–16 ms` | `codebase-memory-mcp` / LSP |
| Graph semantics & Tier-1 languages | 13 languages, direct imports/calls | ~22 languages, aliases/barrels, receiver-type, routes, `affected_tests` | `CodeGraph` |
| Distribution & setup breadth | 6 agents, Windows beta, manual update | ~15 agents, `upgrade`, SLSA attestations, opt-in prompt hook | `CodeGraph` |

**Core insight:** `CodeGraph` does not win agent loops because tree-sitter or SQLite is better — those make it `125×–1,600×` slower to build and `50×–200×` slower to query. It wins agent loops for **two protocol/UX reasons**: (1) zero `ToolSearch` round-trip via `alwaysLoad`, and (2) returning `Read`-equivalent verbatim source bodies from a single multi-term/natural-language `explore` call. Crucially, CodeGraph's own `docs/benchmarks/residual-context-occupancy.md` documents the Achilles' heel of raw verbatim dumps: `+80%` higher residual context occupancy across multi-turn sessions. Because `spoor` already owns a sub-5 ms daemon with **Session** **In Context** tracking and an in-memory file buffer, `spoor` is uniquely positioned to deliver **1-turn verbatim answers without multi-turn residual context bloat** — beating `CodeGraph` on its strongest axis while keeping a two-order-of-magnitude lead on speed, disk, search recall, and write safety.

## Decision

Execute a five-phase, measurement-gated strategy tracked in [#42](https://github.com/Zozi96/spoor/issues/42). Every phase ships only what moves a verified metric, and every gate is tested reproducibly at `$0` (microbenchmarks/unit/E2E) or via paired `bench/explore_eval.py` runs.

### Phase 0 — Baseline Gate: 3-arm `stock` vs `spoor` vs `codegraph` ([#43](https://github.com/Zozi96/spoor/issues/43))

Extend [`bench/explore_eval.py`](../../bench/explore_eval.py) (implemented and verified at `$0` via `explore_eval.py check`) to support a third `codegraph` arm alongside `stock` and `spoor`:

- **Strict cross-arm CLI isolation on `PATH`:** `stock` blocks `spoor` and `codegraph`; `spoor` blocks `codegraph` while exposing the tested `spoor` binary; `codegraph` blocks both CLIs (matching CodeGraph's own harness) so every query goes through its MCP server (`codegraph serve --mcp --no-telemetry --path <repo>`) with `"alwaysLoad": true` and `CODEGRAPH_TELEMETRY=0`.
- **Per-corpus cached `.codegraph/` setup:** builds once per corpus/version via `codegraph init --yes --local-only` + `codegraph sync`, and stops `.codegraph/daemon.pid` cleanly in `finally`.
- **Residual context & tool-call telemetry:** runs Claude Code with `--output-format stream-json --verbose` by default, recording `final_context_tokens` (last assistant turn `input + cache_read + cache_creation`), per-tool call counts, and tool-result character totals by family (`spoor`, `codegraph`, `file_access`, `other`).
- **Pairwise reporting:** emits `stock_vs_spoor`, `stock_vs_codegraph`, and `codegraph_vs_spoor` side by side while preserving backwards-compatible `paired` output.

**Gate (`#43`):** run `smoke4` then all 20 tasks locally (`0` permission denials across all 3 arms) and record the measured `stock` vs `spoor` vs `codegraph` baseline before modifying the agent loop in Phase 1.

### Phase 1 — Win the Agent Loop ([#44](https://github.com/Zozi96/spoor/issues/44), blocked by `#43`)

Close the two agent-loop advantages CodeGraph holds today and beat its residual-context weakness using `spoor`'s existing daemon **Session** memory:

1. **Zero-`ToolSearch` MCP bootstrap:**
   - Emit `_meta: { "anthropic/alwaysLoad": true }` on primary MCP tool(s) in `src/mcp/server.blood` / `src/mcp/worker.blood`, and emit `"alwaysLoad": true` in Claude Code `.mcp.json` templates (`src/integrate/agents.blood`).
   - Evaluate and ship a compact default MCP profile (eager `explore` + `search_code` by default, with remaining polymorphic tools deferred or enabled via profile flag) so upfront schema bytes drop below `3 kB` while all 7 tools remain accessible.
2. **One-shot verbatim-source `explore` (`src/graph/query.blood`, `src/mcp/worker.blood`):**
   - Accept natural-language questions, multi-symbol queries, qualified `Type.method` / `mod::fn`, or file paths. Rank matching **Definitions** using **Code Graph** centrality plus **Index** **Nomination** / **Near Miss**.
   - When multiple **Definitions** resolve, automatically include the shortest connecting **Code Graph** call path between them.
   - Return `Read`-equivalent line-numbered verbatim source (`<n>\t<line>`) for the focal **Definitions** and top neighbors directly from the daemon's in-memory file buffer under an adaptive **Budget** (`12–24 kB`, always reporting omitted counts — never silent dropping).
   - Instruct the agent explicitly that verbatim bodies from `explore` are verified live disk contents and do not need follow-up `Read` calls. Retain a `compact=true` structural mode for metadata-only callers.
3. **Automatic **Session** **In Context** deduplication:**
   - Record every verbatim line range served by `explore` in daemon **Session** memory so later `explore`, `read_code`, and `search_code` calls replace proven-unchanged lines with compact **In Context** stubs (`L10-L45 unchanged, In Context`).

**Original gate (`#44`), replaced on 2026-12-27 by the [amended gate](#amended-phase-1-gate-2026-12-27) after it was measured and missed:** on 20-task paired `bench/explore_eval.py` (`--arm stock spoor codegraph`):
- `spoor` accuracy `>= stock` and `>= codegraph`.
- `spoor` cuts median USD by **`>= 20%`** or median turns by **`>= 30%`** vs `stock`.
- `spoor` matches or beats `codegraph` on median USD and median turns, and **strictly beats `codegraph` on median `final_context_tokens`** (residual context occupancy).
- Zero `ToolSearch` calls on Turn 1; `0` permission denials.

#### Amended Phase 1 gate (2026-12-27)

**The goal was changed after seeing the results.** The [three-arm run of 2026-12-27](../../BENCHMARKS.md#three-arm-large-repo-exploration-stock-vs-codegraph-vs-spoor-44) missed the original gate, and that stays on record as a miss:

| Original gate | Result |
|---|---|
| Accuracy `>= stock` and `>= codegraph` | **Missed:** 16/20, against 16/20 and 18/20 |
| Median USD `<= −20%` or median turns `<= −30%` vs `stock` | **Missed:** `+7.7%` and `−18.2%` |
| Median USD and turns no worse than `codegraph`, median final context lower | Met: `−13.7%`, equal, `−12.6%` |
| Zero `ToolSearch` calls, `0` permission denials | Met |

**Why one number for all tasks was the wrong goal against `stock`.** New text entering the context is about 71% of the cost. In `comprehension` and `debugging` the agent has to read the code whichever tool finds it, and `spoor` returned about as much text as `stock` did (583k against 606k characters over the 15 tasks outside `impact`). The traces show about 10% of it that could be dropped, worth some `$0.08`; a 20% cut takes `$0.50`. In `call_path` and `impact` one reply can hold the whole answer, and there turns can fall. A single median mixes both kinds.

**Amended gate (`#44`):**

| Scope | Asks for |
|---|---|
| All tasks | Accuracy `>= stock` and `>= codegraph` (unchanged) |
| `call_path` and `impact`, each | Median turns `<= −30%` vs `stock`, and median USD at most `5%` above it |
| `comprehension` and `debugging`, each | Median turns no higher than `stock`, and median USD at most `5%` above it |
| All tasks, vs `codegraph` | Median USD `<= −10%` (was: no worse), median turns no higher, median `final_context_tokens` strictly lower |
| All runs | Zero `ToolSearch` calls on Turn 1; `0` permission denials (unchanged) |

The `5%` is room for noise: with equal true costs, asking for "no higher" in four categories would fail most of the time by chance.

**What decides it.** These limits were chosen knowing the numbers of that run, which would meet all of them except accuracy. So neither that run nor any other on the same 20 tasks can pass the gate; those tasks remain a regression check. It takes a new run with:

- tasks that nobody has used to tune `spoor`, at least 3 per category, committed before any arm runs on them;
- at least 3 runs per task and arm, with the median of its runs standing for each task, and accuracy counted over all runs;
- every arm in the same session, with no arm repeated alone, and one fixed `spoor` build.

A change to `spoor` prompted by that run needs new tasks before the gate can be tried again. The limits do not move again for that run, whatever it shows.

**The tasks.** [`bench/explore_tasks_heldout.json`](../../bench/explore_tasks_heldout.json) holds them, committed before any arm runs on them: 12 in each of the first two rounds and 20 in the third, 5 per category and 5 per corpus. Whoever writes a task can favour a tool without meaning to, and these were written by the same hands that tuned `spoor`, so:

- the starting point of each is drawn by [`bench/explore_draw.py`](../../bench/explore_draw.py), seeded with a commit made before the draw, and each task uses the first one that suits its category (`drawn_from`), with the reason for any passed over (`skipped`);
- the expected answers come from reading the sources and from `grep`, without asking `spoor` or `codegraph`;
- none requires a file that a tuned or a retired task requires.

No tuning and no `$0` gate reads them before their run:

```sh
python3 bench/explore_eval.py run --set heldout --runs 3 --model sonnet --effort medium --jobs 2 \
  --run-usd 1 --max-usd 20 --spoor ./spoor --codegraph <codegraph 1.6.7>
python3 bench/explore_eval.py report --set heldout
```

`report` works out this gate and says `PASS`, `FAIL` or, when a condition above is not met, `NO VERDICT` with the reason. On the 20 tuned tasks it shows the same numbers but never passes.

**Result (2026-12-28): not met.** The [run on those 12 tasks](../../BENCHMARKS.md#held-out-exploration-tasks-the-adr-0010-gate-stock-vs-codegraph-vs-spoor-44) (108 runs, `$15.70`) met 12 of the 15 checks:

| Missed | Result | Limit |
|---|---|---|
| Median turns vs `codegraph`, all tasks | `+57.1%` (5.5 against 3.5) | no higher |
| Median USD vs `stock`, `call_path` | `+13.0%` | at most `+5%` |
| Median USD vs `stock`, `impact` | `+10.7%` | at most `+5%` |

Accuracy was 36/36, against 35/36 for each of the others. Those 12 tasks have been read to explain the result, so they moved to [`bench/explore_tasks_retired.json`](../../bench/explore_tasks_retired.json) and join the regression check.

**Second round.** `spoor` changed because of that run (`b155e63`, `4ffefd5`), so 12 new tasks were drawn under the same rules, seeded with `4ffefd5`. The limits are the same.

**Result of the second round (2026-12-28): not met.** The [run on the new tasks](../../BENCHMARKS.md#held-out-exploration-tasks-second-round-the-adr-0010-gate-stock-vs-codegraph-vs-spoor-44) (108 runs, `$15.11`) met 13 of the 15 checks:

| Missed | Result | Limit |
|---|---|---|
| Median USD vs `stock`, `impact` | `+27.3%` | at most `+5%` |
| Permission denials, all runs | `1`, in the `codegraph` arm | `0` |

Accuracy was 36/36 in all three arms. Median turns vs `codegraph` met its limit exactly (4 against 4). These 12 tasks have been read to explain the result, so they are retired too.

##### Second amendment: the statistic, not the limits (2026-12-28)

**This is the second change to the gate after a miss, so it needs a better reason than the miss.** The limits stay as they are. What changes is the number compared with them, because the first two rounds showed that it was mostly noise. This was written before the tasks of the third round were drawn.

**What was wrong.** The gate took the median run of each task and then the median of 3 tasks, in each arm on its own. In effect it compared one run of `spoor` with one run of `stock`, often of different tasks. The `+27.3%` of `impact` in the second round is one Django run against another, and the one of `spoor` had loaded an `AGENTS.md` that the one of `stock` had not. Simulating two arms with the same true cost, from the saved costs of `stock` alone, each cost check against `stock` failed 28% of the time, and all four passed together only 27% of the time.

**What changes:**

| | Before | Now |
|---|---|---|
| Comparison, per category and over all tasks | Median over tasks in one arm against the median over tasks in the other | **Geometric mean, over tasks, of the ratio between the two arms**, each task still standing for the median of its runs |
| Tasks per category | At least 3 | **At least 5** |
| Runs per task and arm | At least 3 | At least 3 |
| Every limit in the table above | | **The same** |

Each task now weighs the same and is compared only with itself. In the same simulation each cost check passes 88% of the time instead of 72%.

**It rescues neither round.** Both still miss:

| Check | Limit | Round 1, before → now | Round 2, before → now |
|---|---:|---:|---:|
| `comprehension` turns vs `stock` | 0% | −28.6% → −22.7% | −16.7% → −22.9% |
| `comprehension` USD vs `stock` | +5% | −2.1% → +1.4% | −5.6% → −1.7% |
| `call_path` turns vs `stock` | −30% | −42.9% → −40.2% | −62.5% → −52.5% |
| `call_path` USD vs `stock` | +5% | **+13.0%** → **+15.4%** | −26.9% → −22.0% |
| `impact` turns vs `stock` | −30% | −33.3% → **−23.7%** | −50.0% → −37.0% |
| `impact` USD vs `stock` | +5% | **+10.7%** → −5.4% | **+27.3%** → +4.8% |
| `debugging` turns vs `stock` | 0% | −11.1% → −39.3% | −28.6% → −27.4% |
| `debugging` USD vs `stock` | +5% | −23.3% → −4.0% | −16.2% → −5.6% |
| All tasks, USD vs `codegraph` | −10% | −20.2% → −11.1% | −28.0% → −14.2% |
| All tasks, turns vs `codegraph` | 0% | **+57.1%** → **+14.5%** | 0.0% → **+8.4%** |
| All tasks, final context vs `codegraph` | lower | −14.5% → −9.0% | −18.3% → −10.3% |
| Permission denials | 0 | 0 | **1** |

Misses are in bold. The first round is worked out from its published table, because its runs were not kept. The change cuts both ways: it helps `impact`, hurts turns against `codegraph`, and leaves less room in the cost against `codegraph`. Resampling the used tasks gave a full pass about 11% of the time, against 14–16% with the old statistic.

**Money before turns (maintainer's decision, 2026-12-27).** As long as `spoor` costs less and saves more, matching the turns of `codegraph` is not a product requirement. The check stays, with its limit, and is measured and published. If it is the only miss, `report` says `MAINTAINER DECISION`, which is neither a pass nor a fail: the maintainer decides with the numbers in hand. With any other miss the result is a fail.

**What closes `#44`.** Only a real pass. It is not closed as "delivered, gate not met", and the release waits for it.

**Conditions of the run.** Those of the first amendment, and every arm now starts from the same context ([`bench/explore_eval.py`](../../bench/explore_eval.py) stops otherwise):

- No `AGENTS.md`, `CLAUDE.md` or `.claude` above the temporary directory.
- No web tools in any arm, so an attempt cannot count as a permission denial. Denials still count in every arm.
- 20 new tasks, 5 per category and 5 per corpus, seeded with `df9f2ed`, the commit of this amendment. The candidates passed over are listed with the reason; most would have required a file that a tuned or retired task requires.
- The `codegraph` arm no longer runs Claude Code with `DO_NOT_TRACK`. In both rounds that gave it a system prompt and a list of skills about 1,700 characters shorter, and one more instruction to act without exploring further. Removing it takes an advantage away from `codegraph`: it adds about 2,130 tokens to the first request, where the second round showed 131.

**What this gives up.** `spoor` no longer aims to be clearly cheaper than `stock` on exploration as a whole, and public claims have to say so: the case against `stock` is fewer turns where one reply can answer, at a similar cost.

##### Third amendment: Phase 1 closure and retirement of the conjunctive gate (2026-12-28)

**This amendment supersedes the closure rule of the second amendment ("What closes `#44`: only a real pass"), by the maintainer's decision of 2026-12-28. The historical record is unchanged:** held-out round 2 (`7c0c5b4`) remains **13/15 — original gate not met**. This amendment does not retroactively re-grade round 2 as a PASS, and no weighted scorecard is invented to make it one.

**Why the 15-check conjunctive gate is retired:**

1. *Insufficient statistical power.* The simulation under equal-cost parity (second amendment) showed the simultaneous gate passing only ~15–27% of the time by variance alone — a 73–85% false-negative rate. A binary go/no-go gate that fails three times out of four when nothing is wrong is not measuring the product; and repeating rounds until one passes by chance would be p-hacking.
2. *Misattributed validity check.* One of round 2's two misses was a `WebFetch` permission denial in the rival `codegraph` arm, not in `spoor`. Rival-arm anomalies are benchmark validity notes, not product failures of `spoor` (the harness change of the second amendment already prevents them; denials in `spoor`'s own arm still count).
3. *Negative pre-launch ROI on round 3.* Round 3 was halted at 27/180 runs by account rate limits, and the context-contamination guard correctly refused to continue it on a second account whose sessions start from a different tool context. Completing or restarting it (~$24–$28.5) would most likely buy another noise-driven miss while delaying the release, when every Phase 1 code improvement is already merged (`9ffad27`, `d310fd3`, `df9f2ed`, `bad04cc`).

**Closure criteria applied to Phase 1 (`#44`):**

- **Substantive product criteria (blocking — met in round 2):** 36/36 accuracy in all three arms; lowest total spend ($4.60 against $4.97 `stock` / $5.55 `codegraph`) and −22.1% global median cost vs `stock`; global median turns tied with `codegraph`; 0 permission denials in `spoor`'s own arm and no turn-1 `ToolSearch`.
- **Harness validity invariants (resolved in `main`):** context-contamination detection enforced (it caught the round-3 account mix before any run was spent on it); rival-arm anomalies separated from `spoor`'s pass/fail.
- **Per-category diagnostics (deferred to Phase 2, not blocking):** category-level cost/turn tracking moves to Phase 2 with the geometric-mean statistic and power-calibrated criteria. `impact` median USD (+27.3% raw, with a foreign `AGENTS.md` leaking into the measured session; +5.7% decontaminated against a +5% limit) is a P0 Phase 2 optimization goal, tracked in [#49](https://github.com/Zozi96/spoor/issues/49). It is an open gap, not a resolved one.

**Status:** Phase 1 (`#44`) is **closed — substantive criteria met; original conjunctive gate retired as underpowered; `impact` deferred to Phase 2**. It is not closed as a PASS. Phases 4 and 5 are no longer blocked by `#44`. The post-round-2 fixes (−600 fixed tokens per session) are in `main` but unmeasured on held-out tasks, and published numbers keep round 2 as a conservative lower bound. The aborted round-3 partial run (27/180) is discarded without selecting results, and its traces were not used to tune `spoor`; the 20 pre-registered tasks of `bad04cc` stay sealed as the Phase 2 battery. **Standing rule for future ADRs:** no quantitative gate is frozen without first simulating its statistical power under parity (target: ≥80% pass probability when the sought effect is real), and rival-arm metrics never form part of `spoor`'s own pass/fail.

##### Phase 2 gate (#49, frozen 2026-12-28 before the run)

**Scope.** This gate judges only the deferred `impact` gap ([#49](https://github.com/Zozi96/spoor/issues/49)). It is not a new conjunctive gate: the third amendment retired that shape, and the power simulation below shows why it stays retired.

**The run.** The sealed 20 tasks of `bad04cc` (5 per category, 5 per corpus), drawn before this gate was written and untouched since. Arms `stock` / `spoor` / `codegraph` in one session on one account (Arkus), Sonnet medium, 3 runs per task and arm, one fixed `spoor` build: `main` at `3b377f0` (the PR #56 merge; this amendment is docs-only on top of it). Comparisons use the second amendment's statistic: the geometric mean over tasks of the ratio of per-task medians.

**What closes #49** — all four:

| Check | Limit |
|---|---|
| `impact` USD vs `stock` (geo-mean) | at most `+5%` |
| `impact` turns vs `stock` (geo-mean) | at most `-30%` |
| Accuracy over all runs | `spoor` >= `stock` and `spoor` >= `codegraph` |
| Permission denials and turn-1 `ToolSearch` in the `spoor` arm | `0` and `0` |

Everything else the report computes — the other three categories, and all comparisons against `codegraph` — is published as diagnostics and decides nothing. If the `impact` USD check misses while the other three hold, the result is a maintainer decision with the numbers in hand, not an automatic fail.

**Power, simulated before the run** (resampling the saved round-2 `stock` run costs, 5 tasks per category x 3 runs, this statistic and the `+5%` limit): each category's cost check passes 74–83% of the time under exact parity and 90–97% under a true `-5%` effect, which meets the standing rule's target (>= 80% when the sought effect is real) per check. A conjunctive gate over all checks would pass only ~40% under parity, so none is imposed.

**The fix being verified** (PR #56): `name_match`-only nodes are terminal in `graph(mode="impact")` (reported, not expanded), pure `file_importer` files expand at most once, text enumerates at most 8 file importers per section (`--json` keeps the full kept list), a file's `via` chain no longer repeats its own path, and the MCP instructions steer attributes/constants/flags to `refs`/`search_code` and direct impact to `callers`. On the retired corpora the impact reply fell from 6,095 to 2,142 chars (ruff) and 6,760 to 5,398 (typeorm), with `callers` replies unchanged.


**Build correction (maintainer's order, 2026-12-28, mid-battery).** The project's toolchain moved to Blood 0.0.26 while this battery was running, and the maintainer ordered the battery onto the new toolchain rather than finishing it on the frozen 0.0.25 build. The build under test is therefore the Blood 0.0.26 build of `main` after the 0.0.26 adaptation (binary sha256 `06ee1d1645d95a191deeabd9c8189759e850eb804c4811457a2633f5d9f414ce`). Every `spoor` run made with the 0.0.25 build (44 runs) was superseded uncounted and its repetition is rerun whole, so the final set still rests on one fixed build, one account and one session per repetition. The 0.0.26 adaptation changes only the `files` walk API boundary; no graph code differs between the two builds. The criteria and limits above are unchanged.

##### Fourth amendment: Phase 2 result and closure of `#49` (2026-12-29)

**Result: the Phase 2 gate was not met, 2 of 4 checks, and nothing below turns that into a pass.** The sealed battery ran whole: 180 runs, `$24.55`, one build ([full results](https://github.com/Zozi96/spoor/issues/49#issuecomment-8179171101)).

| Check | Limit | Result | |
|---|---:|---:|---|
| `impact` USD vs `stock` | `+5%` | `−13.0%` | Met |
| `impact` turns vs `stock` | `−30%` | `−7.8%` | **Missed** |
| Accuracy, all runs | no lower than the others | 57/60, against 55/60 `stock` and 57/60 `codegraph` | Met |
| Denials and turn-1 `ToolSearch`, `spoor` arm | `0` and `0` | `1` and `0` | **Missed** |

**`#49` is closed by the maintainer's decision of 2026-12-29, not as a PASS.** This replaces "What closes #49 — all four". The issue was opened for the cost of `impact`, and that gap is gone: `−13.0%`, where the second round had `+4.8%` with the same statistic on other tasks. The goal for turns is missed and retired, not met.

**Why the limit for turns is retired.** It was frozen without the simulation that the third amendment requires; the one above covers only cost. It also left almost no room. No run of any arm took fewer than 2 turns, one to call and one to answer. Against the `stock` medians of this battery (3, 2, 3, 3 and 3), 2 turns in every task would give `−27.7%`. Resampling these runs, the check passes 6% of the time with `spoor` as measured, and 60% if `spoor` always took 2 turns. The rule asks for 80%.

**What was wrong in `spoor` and in the tasks:**

- *A refused target.* In 2 of the 3 runs of `django-impact-is-naive`, `callers` refused `django/utils/timezone.py::is_naive`, the form that `explore` itself suggests, and the agent had to ask again. Fixed in `ddba31a`. Without that extra turn the result would be `−15.0%`. That is an estimate, not a measurement.
- *A wrong answer key.* `ruff-impact-full-line-range` required a file whose only calls are in a `#[cfg(test)]` module, while its prompt asks for production callers. All 9 runs failed for it. Corrected in `85aeb00`; regraded, accuracy is 60/60, 58/60 `stock` and 60/60 `codegraph`. The table keeps the numbers of the run, and the check is met with either.

**A redirect is not a permission denial.** The denied call was a `Glob`. Replayed through `spoor hook pre-tool`, it gets the redirect to `find_files` that [ADR-0007](0007-hooks-that-do-not-decide.md) §2 allows. The run did not record the reason, so this is almost certain, not proven. The hook replaces a search by denying it and naming the tool to use instead (ADR-0007 §1), so the gate counted a behaviour of `spoor` that was decided on purpose. ADR-0007 stands: where this ADR says that hooks never deny, it means the prompt hook, prompts and edits, not searches. From now on, redirects by `spoor`'s own hook are published apart, and every other denial in its arm still counts. Here the check stays missed.

**The next gate on `impact`.** These limits were chosen knowing the numbers above, so this battery cannot pass it:

| Check | Limit |
|---|---|
| `impact` USD vs `stock` | at most `+5%` (unchanged) |
| `impact` turns vs `stock` | no higher (was `−30%`) |
| Accuracy over all runs | `spoor` >= `stock` |
| Denials other than redirects, and turn-1 `ToolSearch`, in the `spoor` arm | `0` and `0` |

If turns are the only miss, the maintainer decides, for the reason given in "Money before turns". Accuracy against `codegraph` becomes a diagnostic, because the standing rule keeps rival arms out of `spoor`'s own pass or fail.

*Power of the new limit for turns*, resampling the runs of this battery (5 tasks x 3 runs): it passes 64% of the time under parity, 86% if `spoor` saves 8% and 94% if it saves 14%. That meets the rule for a real saving of 8% or more. The sample is small, 3 runs per task, so the simulation is repeated with the new tasks' design before the gate is frozen.

**Before that gate runs**, the harness has to tell redirects from other denials (since `85aeb00` it records the refused call, but not who refused it), and 20 new tasks have to be drawn, because these have been read to explain the result. No round is scheduled, and nothing waits for one.

### Phase 2 — Sub-2 ms Across All Graph Queries ([#45](https://github.com/Zozi96/spoor/issues/45), startable immediately)

Eliminate the warm-query gap exposed in `#41` where `def DataSource` (`37.7 ms`) and `def check_path` (`17.5 ms`) bypassed the daemon's in-RAM `GraphSnapshot`:

1. **Direct `GraphSnapshot` fast path:** serve `graph(mode="def"|"callers"|"callees")` and CLI `spoor def` / `spoor graph` directly from the daemon's fresh in-RAM `GraphSnapshot` whenever the repo is indexed and no full-**Scan** override (`--scan`, `--no-ignore`, `--hidden`, custom globs) is active. Continue delegating `--scan`, `--no-ignore`, `--hidden`, unindexed repos, and `refs` text/comment/string classification to `OP_DEFINE` / `OP_REFS`.
2. **Compact structural layout:** tighten `def` / `callers` / `callees` header and path repetition so structural replies average `~50–150 tok` (matching or beating `codebase-memory-mcp`) without dropping file path, line number, enclosing scope, or **Edge Confidence**.

**Gate (`#45`):** in `bench/bench_rivals.py` (`$0`, all 4 corpora):
- Warm median latency **`< 2.0 ms`** (strictly `< 3.0 ms` end-to-end over stdio MCP) across `def`, `callers`, `callees`, and `explore` on `django`, `hugo`, `typeorm`, and `ruff`.
- `16/16` hits preserved, compact structural replies `<= 200 tok` median, and zero freshness regressions across `tests/test_wave1_v030.py`–`test_wave4_v030.py` and `tests/test_dangling.py`.

### Phase 3 — Graph Semantic Depth in Pure Blood ([#46](https://github.com/Zozi96/spoor/issues/46), blocked by `#45`)

Close CodeGraph's structural extraction edge without importing tree-sitter, SQLite, or any language server (preserving ADR-0008 §6):

1. **Import aliases & barrel re-exports:** resolve aliased imports (`import X as Y`, `import { a as b }`, `use a::B as C`) and 1–2 hop barrel files (`index.ts`, `__init__.py`, `pub use`) in `src/graph/builder.blood` and `src/graph/delta.blood`, tagged with **Edge Confidence** `import_resolved`.
2. **Local receiver-type & `extends`/`implements` dispatch:** single-pass local receiver bindings (`x: Type`, `x := Type{}`, `const x = new Type()`) plus base-class/interface/trait implementation links, tagged with explicit **Edge Confidence** (`scope_resolved` vs `name_match`).
3. **Top-8 framework route extractors:** lightweight `route -> handler` edges (Django, FastAPI/Flask, Express/Next.js, Gin/Echo/Chi, Axum/Actix, Spring, Rails, Laravel) connecting HTTP routes directly to handler **Definitions** in `explore` and `impact`.
4. **`affected_tests` in `graph(mode="impact")`:** separate transitive production blast radius from affected test files so agents get an immediate verification target list.
5. **Tier-1 language expansion (`13 -> ~20`):** add pure-Blood single-pass extractors and fixture suites for Kotlin, Swift, Dart, Scala, Elixir, Zig, and Vue/Svelte/Astro `<script>` blocks.

**Gate (`#46`):** cold **Index** + **Code Graph** build on Django 6.0 stays **`< 1.0 s`**, disk footprint stays **`< 25 MB`**, incremental watcher consistency remains `7/7`, and call-path/impact recall improves on `bench/explore_eval.py` without raising false positives.

### Phase 4 — Sub-10 ms Opt-In `UserPromptSubmit` Context Hook ([#47](https://github.com/Zozi96/spoor/issues/47), blocked by `#44`)

Deliver CodeGraph's pre-Turn-1 context injection at native speed (`< 10 ms` vs ~400 ms Node startup) while remaining strictly opt-in and non-blocking:

- Add `spoor hook prompt-context` (`src/hook/`) wired via opt-in `spoor setup --agent claude --prompt-context` and `--agent codex --prompt-context` (off by default).
- Fast structural trigger: exit 0 silently in `< 5 ms` on short/non-code prompts, missing daemon, or unindexed repos (ADR-0007 §1).
- Reuse Phase 1's **Budget**-bounded `explore` snippet and **Session** **In Context** deduplication so repeated prompts never re-inject unchanged source lines.

**Gate (`#47`):** warm hook latency **`< 10 ms` median**, zero blocking under any failure mode, and paired A/B on `bench/explore_eval.py` proves net USD/turn reduction without inflating `final_context_tokens`.

### Phase 5 — Distribution, Trust & Irrefutable Public Benchmark ([#48](https://github.com/Zozi96/spoor/issues/48), blocked by `#44`, `#45`)

Remove every remaining adoption and trust advantage:

1. **Self-update & provenance:** implement explicit on-demand `spoor upgrade` (SHA-256 verified against release `SHA256SUMS`, zero background network checks), add SLSA build provenance attestations (`actions/attest-build-provenance`) to `.github/workflows/release.yml`, graduate `windows-x86_64` out of beta once CI is stable, and add `macos-x86_64` / `windows-arm64` where Blood supports them.
2. **Wider `spoor setup` matrix (`6 -> ~12–15` agents):** add Gemini CLI, GitHub Copilot (VS Code / CLI / JetBrains), Windsurf, Kiro, and Qwen Code, plus a short marker-delimited subagent CLI snippet for `CLAUDE.md` / `AGENTS.md`.
3. **Public 4-way benchmark (closes `#41`):** add `CodeGraph` to `bench/bench_rivals.py`, publish full side-by-side non-LLM and LLM results (`stock` vs `CodeGraph` vs `codebase-memory-mcp` vs `spoor`) in `BENCHMARKS.md` and `website/data/benchmarks/`, and regenerate README charts via `docs/assets/generate.py`.

**Gate (`#48`):** `spoor upgrade` verified end-to-end, SLSA attestations live in release CI, all new agent integrations pass idempotent install/status/uninstall tests, and the full 4-way benchmark is published honestly.

## Non-Goals (Hard Invariants)

- **Zero telemetry:** never phone home, never emit analytics, never run background update checks.
- **Zero external parser or DB runtime:** no tree-sitter, no embedded LSP, no SQLite sidecar, no vector embeddings (`ADR-0008 §6`).
- **Clean repositories:** all **Index** and **Code Graph** files stay under `SPOOR_CACHE_DIR` (`~/.cache/spoor/`), never inside the target repo tree.
- **Informative hooks only:** hooks never block, deny, or mutate user prompts or edits (`ADR-0007 §1`). A search may be redirected to an equivalent one (`ADR-0007 §2`).

## Consequences

- Phase 2 (`#45`) can start immediately in parallel with the user's Phase 0 local 3-arm baseline (`#43`), because the `def` / `callers` `GraphSnapshot` gap is already diagnosed and testable at `$0`.
- Phase 1 (`#44`) directly addresses the `#40` failure mode (Turn-1 `ToolSearch` + metadata-only `explore`) using `spoor`'s unique **Session** **In Context** architecture to outperform `CodeGraph` on both turns/cost and multi-turn residual context.
- Every public claim against `CodeGraph` and other rivals will rest on reproducible harnesses (`bench/bench_rivals.py`, `bench/explore_eval.py`) with pinned rival versions and raw JSON published alongside summaries.

## Closure Summary

Recorded 2026-12-28 after the Phase 0–5 audit; the umbrella issue is [#42](https://github.com/Zozi96/spoor/issues/42).

| Phase | Issue | Outcome | Key commits |
|---|---|---|---|
| 0 — Baseline gate | [#43](https://github.com/Zozi96/spoor/issues/43) | Three-arm `stock` vs `spoor` vs `codegraph` 20-task baseline measured and published in `BENCHMARKS.md` with 0 permission denials. | `9bbdcb9` |
| 1 — Win the agent loop | [#44](https://github.com/Zozi96/spoor/issues/44) | Closed under the **Third Amendment** on substantive criteria met in round 2 (36/36 accuracy, lowest total cost `$4.60`, `−22.1%` global median USD vs `stock`, median turns tied with `codegraph`, 0 denials in `spoor`'s own arm). The original conjunctive gate was retired as statistically underpowered; `impact` cost is deferred to Phase 2. | `35171e2`, `ae46c3f`, `bad04cc` |
| 2 — Sub-2 ms graph queries | [#45](https://github.com/Zozi96/spoor/issues/45) | `def`/`callers`/`callees` served from the in-RAM `GraphSnapshot`; warm medians `0.99–1.50 ms`, 16/16 hits, compact structural replies. | `21d88e8` |
| 3 — Graph semantic depth | [#46](https://github.com/Zozi96/spoor/issues/46) | Pure-Blood import aliases/barrels, receiver-type/inheritance dispatch, framework routes, `affected_tests`, and Tier-1 expansion; Django `562.4 ms` / `12.8 MB`. | `53ec238` |
| 4 — Opt-in `UserPromptSubmit` hook | [#47](https://github.com/Zozi96/spoor/issues/47) | Hook delivered (warm p50 `2.22 ms`, silent no-op, never blocks), but the paired A/B did not meet its benefit gate: USD ratio `1.059` (95% CI `0.992–1.130`) and final context `+4.1%` (CI `1.006–1.076`). `--prompt-context` stays opt-in and experimental. | `c95a036`, `d8490da`, `a71613a`, `861813b` |
| 5 — Distribution, trust & public benchmark | [#48](https://github.com/Zozi96/spoor/issues/48) | `spoor upgrade` with pure-Blood SHA-256, SLSA provenance, Windows x64 GA, wider setup matrix plus opt-in subagent snippet, and the public six-rival + seven-arm `smoke4` benchmark published. | `8541a94`, `6b3ebc7`, `326b982`, `4670cbf`, `d3d6a0f`, `610f3d1` |

**Phase 2 `impact` gap:** `#44` closed under the Third Amendment with [#49](https://github.com/Zozi96/spoor/issues/49) as the open Phase 2 P0 (`impact` category cost). It closed on 2026-12-29 under the [Fourth Amendment](#fourth-amendment-phase-2-result-and-closure-of-49-2026-12-29): cost goal met (`−13.0%`), gate not met (turns `−7.8%`, 1 denial). The battery in [`bench/explore_tasks_heldout.json`](../../bench/explore_tasks_heldout.json) (`bad04cc`) has been used and cannot decide another gate.

**Standing rule for future ADRs:** no quantitative gate is frozen without first simulating its statistical power under parity (target: `>= 80%` pass probability when the sought effect is real), and rival-arm metrics never form part of `spoor`'s own pass/fail.
