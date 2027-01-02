---
sidebar_position: 10
description: "spoor FAQ: ripgrep scope, stale indexes, the daemon, platforms, the Blood pre-alpha pin, and full removal."
---

# FAQ

## Is spoor a ripgrep replacement?

<Mascot pose="lost" aside />

<BloodStamp cut={1}>Not a full one</BloodStamp> For agent-driven search in indexed or large repositories, that is the
point. It is not a full `rg` replacement: no `--replace`, no inverted
matches, no PCRE lookaround. See [Status and limits](./limits.md). For one-off searches
in small unindexed directories it deliberately steps aside and scans
(or lets your existing tools work: the hook only redirects when an
index exists or the repo has 500+ files).

## Can a stale index hide a match?
<BloodStamp cut={2}>No</BloodStamp> The index only nominates candidates from stored facts (paths, mtimes,
sizes, trigrams); every reported match is verified against current file
content, and in daemon mode watch events drain before every query. The
one honest exception class is an edit that preserves both mtime and size;
`spoor index --rebuild` covers it.

## What happens to an index in an older format?
<BloodStamp cut={3}>It is rebuilt</BloodStamp> When the index format changes, spoor notices the older index, scans
instead and says so, and the next `spoor index` rebuilds it.

## Is the daemon safe to leave running?
<BloodStamp cut={4}>Yes</BloodStamp> It binds only `127.0.0.1` on an ephemeral port and requires a 256-bit
token on every RPC (stored in a `0600` file inside a `0700` runtime
directory). Indexed repos stay watched in the background by default so
their indexes never go stale; run `spoor index unwatch <repo>` to opt a
repo out (unwatched repos detach after 30 idle minutes, and the daemon
exits after 15 idle minutes with nothing attached). `spoor daemon stop`
flushes all pending changes before exiting.

## Which platforms are supported?
<BloodStamp cut={1}>macOS, Linux and Windows</BloodStamp> Prebuilt binaries: macOS arm64, Linux x86-64, Linux arm64 and Windows x64,
all built and tested in CI. The Windows build uses Blood's experimental Windows
target. There is no build for Intel macOS or Windows arm64.

## Blood is pre-alpha. Does that make spoor risky?
<BloodStamp cut={2}>The version is pinned</BloodStamp> spoor pins Blood 0.0.30 exactly, ships as a single prebuilt binary
(nothing to compile for end users), and its entire behavior is covered by
unit, CLI, MCP, installer, integration, and parity suites that run on
three OS targets for every release.

## Does it work in cloud sessions?
<BloodStamp cut={4}>Yes</BloodStamp> Install the binary and build the **Index** in the environment setup script;
the daemon starts on the first call and requires no network after install. See
[Cloud and disposable environments](./cloud.md).

## How do I remove everything spoor installed?
<BloodStamp cut={3}>Two commands</BloodStamp> `spoor setup remove` undoes agent integrations;
`spoor uninstall` additionally stops the daemon and removes the
binary. `spoor index drop <repo>` removes one repo's index.
