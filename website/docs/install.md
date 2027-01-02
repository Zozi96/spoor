---
description: "Install spoor: one-line installer with checksum verification, from-source build with pinned Blood 0.0.30, doctor, uninstall."
sidebar_position: 3
---

# Install

## Prebuilt binary (recommended)

No Blood or Clang required:

```sh
curl --proto '=https' --tlsv1.2 -fsSL https://raw.githubusercontent.com/Zozi96/spoor/main/install.sh | sh
```

<Trail
  stops={[
    {title: 'Download', body: 'The latest release for macOS arm64, Linux x86-64 or Linux arm64'},
    {title: 'Verify', body: <>Its SHA-256 checksum, against <code>SHA256SUMS.txt</code></>},
    {title: 'Install', body: <>To <code>~/.local/bin/spoor</code></>},
    {title: 'Set up', body: <>Runs <code>spoor setup</code> for any detected agents and starts the daemon</>},
  ]}
/>

Pass `--no-setup` (`SPOOR_NO_SETUP=1`) to skip agent auto-setup, or
`--no-daemon` (`SPOOR_NO_DAEMON=1`) to skip starting the background daemon.

Customize version, destination, setup, or daemon behavior:

```sh
curl --proto '=https' --tlsv1.2 -fsSL https://raw.githubusercontent.com/Zozi96/spoor/main/install.sh | sh -s -- --version X.Y.Z --dir /usr/local/bin --no-setup --no-daemon
# or: SPOOR_VERSION=X.Y.Z SPOOR_INSTALL_DIR=/usr/local/bin SPOOR_NO_SETUP=1 SPOOR_NO_DAEMON=1
```

## Windows x64 (PowerShell)

Windows x64 ships as `spoor-X.Y.Z-windows-x86_64.zip`, built on Blood `0.0.30`'s experimental Windows target. Install with the one-line PowerShell installer (PowerShell 5.1+ or `pwsh`):

```powershell
irm https://raw.githubusercontent.com/Zozi96/spoor/main/install.ps1 | iex
```

`install.ps1` downloads the latest `windows-x86_64.zip` release over TLS 1.2+, verifies its SHA-256 against `SHA256SUMS.txt`, inspects the ZIP before extracting `spoor.exe` to `%LOCALAPPDATA%\Programs\spoor`, adds that folder to your User `PATH`, runs `spoor setup`, and starts the background daemon (`spoor daemon start`).

Customize version, destination, or opt out of setup, daemon start, or `PATH` changes:

```powershell
& ([scriptblock]::Create((irm https://raw.githubusercontent.com/Zozi96/spoor/main/install.ps1))) -Version X.Y.Z -Dir C:\tools\spoor -NoSetup -NoDaemon -NoPath
# or: $env:SPOOR_VERSION="X.Y.Z"; $env:SPOOR_INSTALL_DIR="C:\tools\spoor"; $env:SPOOR_NO_SETUP="1"; $env:SPOOR_NO_DAEMON="1"; $env:SPOOR_NO_PATH="1"; irm https://raw.githubusercontent.com/Zozi96/spoor/main/install.ps1 | iex
```

Blood `0.0.30` publishes only `linux-x86_64`, `linux-arm64`, `macos-arm64` and `windows-x86_64`, so `macos-x86_64` and `windows-arm64` have no artifact yet.

**Windows limits:**
- Blood `0.0.30`'s Windows x64 build is experimental.
- `install.sh` and `tests/test_install.sh` are POSIX-only; Windows uses `install.ps1` and `tests/test_install.ps1`.
- Creating symlinks without Developer Mode / elevated privilege is unavailable; symlink-specific unit checks are probed and skipped when Windows denies symlink creation, and POSIX `chmod` / newline-in-filename checks do not apply to NTFS.
- Runtime files default to `%LOCALAPPDATA%\spoor`; new indexes live in `<repo>/.spoor/` by default (linked git worktrees use `<gitdir>/spoor/` on POSIX and the user cache on Windows or read-only git folders), with existing cache indexes under `%LOCALAPPDATA%\spoor\indexes` kept and `SPOOR_CACHE_DIR` overriding to that cache.

## From source

Requires Blood **0.0.30** (pinned) and Clang 16+:

```sh
git clone https://github.com/Zozi96/spoor.git && cd spoor
blood pkg fetch
./build.sh            # produces ./spoor
```

On Windows x64, load the Visual Studio C++ Build Tools environment (`vcvars64.bat`), add LLVM (`clang.exe`) and the pinned Blood **0.0.30** Windows x64 archive to `PATH`, then run:

```sh
blood pkg fetch
blood check
blood build spoor.main --release -o ./spoor.exe
```

There are no custom C or Rust files: the regex engine, directory walker, and
filesystem watcher are Blood packages pinned in `package.lock`.

## Verify

```sh
spoor --version   # confirm the binary runs
spoor doctor      # audits binary, daemon, and agent integrations
```

Using a cloud or disposable agent session (Claude Code on the web, Copilot,
Codex Cloud, Cursor, Dev Containers, or GitHub Actions)? See
[Cloud and disposable environments](./cloud.md).

## Upgrade

`spoor upgrade --check` reports whether a newer release exists and `spoor upgrade` replaces the running binary after SHA-256 verification and an atomic swap, then restarts the daemon and re-attaches any previously watched repositories (set `SPOOR_NO_DAEMON=1` to skip restarting the daemon). Network access happens only on explicit invocation; there are no background update checks.

```sh
spoor upgrade --check
spoor upgrade
```

## Uninstall

```sh
spoor uninstall            # removes integrations (unless --keep-integrations), stops the daemon, removes the binary
spoor uninstall --dry-run  # preview everything first
```
