---
description: "Run spoor in cloud and disposable agent sessions: Claude Code on the web, Copilot cloud agent, Codex Cloud, Cursor, Dev Containers, and GitHub Actions."
sidebar_position: 8
---

# Cloud and disposable environments

Cloud and disposable sessions start from a fresh clone with no `spoor` binary,
no **Index**, and no running daemon.

## The idea in three lines

1. Install `spoor` and build the **Index** in the environment setup script.
2. Check your agent configuration into the repository (or run `spoor setup` during setup).
3. Nothing else is needed: the daemon starts by itself on the first call.

## Claude Code on the web

Paste this into the environment's **Setup script** (see
[Claude Code on the web](https://code.claude.com/docs/en/claude-code-on-the-web)
and [cloud environments](https://code.claude.com/docs/en/cloud-environments)):

```sh
curl --proto '=https' --tlsv1.2 -fsSL https://raw.githubusercontent.com/Zozi96/spoor/main/install.sh \
  | sh -s -- --dir /usr/local/bin --no-setup --no-daemon \
  || echo "spoor could not be installed; the session goes on without it"
if [ -d my-repo ] && command -v spoor >/dev/null; then (cd my-repo && spoor index --no-daemon); fi
```

Details that are easy to get wrong:

- **Where and when it runs.** The setup script runs for each new session before
  Claude starts, in the folder *above* the cloned repository — hence `cd my-repo`.
- **Do not break startup.** A setup script that exits non-zero keeps the session
  from starting, hence the `|| echo ...` fallback and the `if [ -d ... ]` guard.
- **Network access.** If the environment uses limited network access, allow
  these three hosts so `install.sh` can fetch the script, checksums, and release
  archive:
  - `raw.githubusercontent.com`
  - `github.com`
  - `release-assets.githubusercontent.com` (where GitHub redirects release downloads)

  After installation, `spoor` makes no network requests.

## Configuration in the repository

To have an agent use `spoor` automatically in every fresh clone, commit
`.mcp.json` for the MCP server and (optionally) run `spoor setup --scope project`
to write project-scoped hooks into the repository.

If a contributor or environment opens the repository **without** `spoor` on
`PATH`:

- In a Claude Code cloud session, `.mcp.json` fails to start with:

  ```text
  Executable not found in $PATH: spoor
  ```

- When `/bin/sh` tries to run a configured hook or MCP command without `spoor`
  installed:

  ```text
  /bin/sh: 1: spoor: not found
  ```

The agent continues with its built-in tools. If committed hooks are a nuisance
for teammates who do not install `spoor`, keep only `.mcp.json` in the repo —
or run `spoor setup --no-daemon` inside the cloud setup script instead, which
configures only the ephemeral machine user.

## Other environments

### GitHub Copilot cloud agent

Create `.github/workflows/copilot-setup-steps.yml` with a job named **exactly**
`copilot-setup-steps` (see
[Customize the agent environment](https://docs.github.com/en/copilot/how-tos/use-copilot-agents/coding-agent/customize-the-agent-environment)):

```yaml
name: Copilot Setup Steps
on: workflow_dispatch
jobs:
  copilot-setup-steps:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - name: Install spoor and build Index
        run: |
          curl --proto '=https' --tlsv1.2 -fsSL https://raw.githubusercontent.com/Zozi96/spoor/main/install.sh \
            | sh -s -- --dir /usr/local/bin --no-setup --no-daemon \
            || echo "spoor could not be installed; the session goes on without it"
          if command -v spoor >/dev/null; then spoor index --no-daemon; fi
```

### OpenAI Codex Cloud

Open **Settings > Codex Cloud > Environments** and place the install and
`spoor index --no-daemon` commands in the environment's **Install script**
(see [Codex cloud environments](https://developers.openai.com/codex/environments/cloud-environments)).
With the **Package managers** preset, `github.com` and
`release-assets.githubusercontent.com` are allowed; add
`raw.githubusercontent.com` under **Additional allowed domains**.

### Cursor cloud agents

Configure `.cursor/environment.json` with an `install` (or `baseInstall`)
command that installs `spoor` and runs `spoor index --no-daemon` (see the
[Cursor cookbook agent-readiness example](https://github.com/cursor/cookbook/blob/main/software-factory/agent-readiness/README.md)
which documents `name`, `install`, and `start`, and
[cloud-agent setup docs](https://cursor.com/docs/cloud-agent/setup) which
document `baseInstall`, `install`, and `start` — note that URL currently renders
Grok Build / SpaceXSI documentation).

```json
{
  "install": "curl --proto '=https' --tlsv1.2 -fsSL https://raw.githubusercontent.com/Zozi96/spoor/main/install.sh | sh -s -- --dir /usr/local/bin --no-setup --no-daemon && spoor index --no-daemon || true"
}
```

### Dev Containers

Add a `postCreateCommand` string to `.devcontainer/devcontainer.json` (per the
[Dev Container metadata reference](https://containers.dev/implementors/json_reference/),
string commands execute in `/bin/sh` from `workspaceFolder`):

```json
{
  "postCreateCommand": "curl --proto '=https' --tlsv1.2 -fsSL https://raw.githubusercontent.com/Zozi96/spoor/main/install.sh | sh -s -- --dir /usr/local/bin --no-setup --no-daemon && spoor index --no-daemon || true"
}
```

### GitHub Actions

In any `.github/workflows/*.yml` job (see the
[GitHub Actions quickstart](https://docs.github.com/en/actions/get-started/quickstart)),
install `spoor` with `--no-setup --no-daemon` into `/usr/local/bin` and run
`spoor index --no-daemon` after `actions/checkout`.

## Pin a version

To ensure every disposable session downloads the exact same binary, pass
`--version X.Y.Z` to `install.sh` (or set `SPOOR_VERSION=X.Y.Z`):

```sh
curl --proto '=https' --tlsv1.2 -fsSL https://raw.githubusercontent.com/Zozi96/spoor/main/install.sh \
  | sh -s -- --version X.Y.Z --dir /usr/local/bin --no-setup --no-daemon
```

## What to expect

- **Indexing time.** In `BENCHMARKS.md`, 11 of 13 repositories finish indexing
  in about 5 s or less; the largest (LLVM, 196,154 files) took 33.1 s.
- **Ephemeral state.** The **Index**, the **Journal**, and **Session** memory
  live on the container disk and disappear when the session ends.
- **Shallow clones.** Many cloud environments use shallow clones. Search and
  the **Code Graph** work normally; only optional git co-change history skips
  building below 200 commits and reports `history: none (shallow clone, N commits)`
  in `spoor index status`.

## Check that it works

Inside the repository, run `spoor doctor` and one **Code Graph** query (such as
`spoor graph impact <file>`):

```text
$ spoor doctor
binary: /usr/local/bin/spoor
git: /usr/bin/git (2.56.1)
daemon: running (pid 536134, repos 1)
daemon log: /home/user/.cache/spoor/daemon.log
index: active at /workspace/my-repo (/workspace/my-repo/.spoor)
claude: not installed
...
```

(If you ran `spoor setup`, the configured agent line reports `ok` instead of
`not installed`.)
