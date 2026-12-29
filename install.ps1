<#
.SYNOPSIS
PowerShell installer for prebuilt Windows x64 spoor binaries.

.DESCRIPTION
Usage:
  irm https://raw.githubusercontent.com/Zozi96/spoor/main/install.ps1 | iex
  pwsh -File install.ps1 [-Version VER] [-Dir DIR] [-Repo OWNER/REPO]
  pwsh -File install.ps1 -Archive FILE -Checksums FILE [-Dir DIR] [-NoSetup] [-NoDaemon] [-NoPath]

Security properties:
  - HTTPS-only (TLS 1.2+) downloads via Invoke-WebRequest with timeouts (falls back to gh).
  - Local -Archive and -Checksums are staged into a private temp dir once before
    verification (no TOCTOU across verify/inspect/extract).
  - Fail-closed SHA-256 verification against SHA256SUMS.txt before opening the ZIP.
  - Pre-extraction ZIP inspection via System.IO.Compression.ZipFile: allows only a
    single regular file named `spoor.exe` (or `./spoor.exe`) with no symlinks,
    directories, extra members, absolute paths, or `..` segments, and streams it
    directly to a fixed destination path (Zip-Slip impossible).
  - Smoke-tests the staged binary (`--version`) before swapping into place via
    same-directory atomic rename, without following an existing symlink target.
#>
[CmdletBinding()]
param(
    [string]$Version = '',
    [string]$Dir = '',
    [string]$Repo = '',
    [string]$Archive = '',
    [string]$Checksums = '',
    [switch]$NoSetup,
    [switch]$NoDaemon,
    [switch]$NoPath,
    [switch]$Help
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'

function Write-Info {
    param([string]$Message)
    Write-Output $Message
}

function Write-Warn {
    param([string]$Message)
    [Console]::Error.WriteLine("spoor-install: $Message")
}

function Stop-Install {
    param([string]$Message)
    throw "spoor-install: $Message"
}

function Show-Usage {
    @'
usage: install.ps1 [options]
  -Version VER       Install exact X.Y.Z (or vX.Y.Z / "latest"; default: $env:SPOOR_VERSION or latest)
  -Dir DIR           Install directory (default: $env:SPOOR_INSTALL_DIR or $env:LOCALAPPDATA\Programs\spoor)
  -Repo OWNER/REPO   GitHub repository (default: $env:SPOOR_REPO or Zozi96/spoor)
  -Archive FILE      Install from a local .zip archive instead of downloading
  -Checksums FILE    Local SHA256SUMS.txt to verify -Archive against
  -NoSetup           Install only the binary without auto-configuring agents ($env:SPOOR_NO_SETUP=1)
  -NoDaemon          Do not start the background daemon after installing ($env:SPOOR_NO_DAEMON=1)
  -NoPath            Do not modify the User PATH environment variable ($env:SPOOR_NO_PATH=1)
  -Help              Show this help
'@
}

function Test-Semver {
    param([string]$Value)
    return $Value -cmatch '^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$'
}

function Test-RepoSlug {
    param([string]$Value)
    if ([string]::IsNullOrEmpty($Value)) { return $false }
    if ($Value.Contains('..')) { return $false }
    return $Value -cmatch '^[A-Za-z0-9._-]+/[A-Za-z0-9._-]+$'
}

function Test-Hex64 {
    param([string]$Value)
    return $Value -cmatch '^[0-9a-fA-F]{64}$'
}

function Test-IsWindowsHost {
    if ($PSVersionTable.PSVersion.Major -lt 6) { return $true }
    return [bool]$IsWindows
}

function Get-WindowsTarget {
    $arch = ''
    try {
        $arch = [System.Runtime.InteropServices.RuntimeInformation]::OSArchitecture.ToString()
    } catch {
        $arch = ''
    }
    if ([string]::IsNullOrEmpty($arch)) {
        if (-not [string]::IsNullOrEmpty($env:PROCESSOR_ARCHITEW6432)) {
            $arch = $env:PROCESSOR_ARCHITEW6432
        } elseif (-not [string]::IsNullOrEmpty($env:PROCESSOR_ARCHITECTURE)) {
            $arch = $env:PROCESSOR_ARCHITECTURE
        }
    }
    switch ($arch.ToUpperInvariant()) {
        'X64'   { return 'windows-x86_64' }
        'AMD64' { return 'windows-x86_64' }
        default { Stop-Install "unsupported Windows architecture: $arch (supported: x86_64 / AMD64)" }
    }
}

function Enable-Tls12 {
    try {
        $proto = [Net.SecurityProtocolType]::Tls12
        if ([Enum]::GetNames([Net.SecurityProtocolType]) -contains 'Tls13') {
            $proto = $proto -bor [Net.SecurityProtocolType]::Tls13
        }
        [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor $proto
    } catch {
        # Modern .NET / PowerShell 7 delegates TLS selection to the OS.
    }
}

function Resolve-LatestVersion {
    param([string]$RepoSlug)
    $tag = ''
    $headers = @{ 'User-Agent' = 'spoor-installer' }

    # 1. Follow /releases/latest redirect (avoids GitHub API unauthenticated rate limits).
    try {
        $resp = Invoke-WebRequest -UseBasicParsing -Uri "https://github.com/$RepoSlug/releases/latest" -Headers $headers -MaximumRedirection 5 -TimeoutSec 30
        $finalUri = ''
        if ($null -ne $resp.BaseResponse) {
            if ($resp.BaseResponse.PSObject.Properties['ResponseUri'] -and $null -ne $resp.BaseResponse.ResponseUri) {
                $finalUri = $resp.BaseResponse.ResponseUri.AbsoluteUri
            } elseif ($resp.BaseResponse.PSObject.Properties['RequestMessage'] -and $null -ne $resp.BaseResponse.RequestMessage -and $null -ne $resp.BaseResponse.RequestMessage.RequestUri) {
                $finalUri = $resp.BaseResponse.RequestMessage.RequestUri.AbsoluteUri
            }
        }
        if ($finalUri -match '/releases/tag/([^/?#]+)') {
            $tag = $Matches[1]
        }
    } catch {
        $tag = ''
    }

    # 2. Fallback to GitHub Releases API.
    if ([string]::IsNullOrEmpty($tag)) {
        try {
            $apiHeaders = @{ 'User-Agent' = 'spoor-installer'; 'Accept' = 'application/vnd.github+json' }
            $rel = Invoke-RestMethod -Uri "https://api.github.com/repos/$RepoSlug/releases/latest" -Headers $apiHeaders -TimeoutSec 30
            if ($null -ne $rel -and $rel.PSObject.Properties['tag_name'] -and -not [string]::IsNullOrEmpty([string]$rel.tag_name)) {
                $tag = [string]$rel.tag_name
            }
        } catch {
            $tag = ''
        }
    }

    # 3. Fallback to gh CLI if installed.
    if ([string]::IsNullOrEmpty($tag) -and (Get-Command gh -ErrorAction SilentlyContinue)) {
        try {
            $ghOut = & gh release view --repo $RepoSlug --json tagName --jq .tagName 2>$null
            if ($LASTEXITCODE -eq 0 -and -not [string]::IsNullOrEmpty($ghOut)) {
                $tag = ([string]$ghOut).Trim()
            }
        } catch {
            $tag = ''
        }
    }

    if ([string]::IsNullOrEmpty($tag)) {
        Stop-Install "no releases published yet for $RepoSlug (or unable to resolve latest release)"
    }
    $ver = if ($tag.StartsWith('v')) { $tag.Substring(1) } else { $tag }
    if (-not (Test-Semver $ver)) {
        Stop-Install "latest release tag '$tag' from $RepoSlug is not a valid semver (expected vX.Y.Z)"
    }
    return $ver
}

function Save-ReleaseFile {
    param(
        [string]$Url,
        [string]$OutFile,
        [string]$RepoSlug,
        [string]$Tag,
        [string]$AssetName
    )
    $headers = @{ 'User-Agent' = 'spoor-installer' }
    try {
        Invoke-WebRequest -UseBasicParsing -Uri $Url -Headers $headers -OutFile $OutFile -TimeoutSec 300
        return
    } catch {
        if (Get-Command gh -ErrorAction SilentlyContinue) {
            & gh release download $Tag --repo $RepoSlug --pattern $AssetName --output $OutFile 2>$null
            if ($LASTEXITCODE -eq 0 -and (Test-Path -LiteralPath $OutFile -PathType Leaf)) {
                return
            }
        }
        Stop-Install "failed to download $Url ($($_.Exception.Message))"
    }
}

function Assert-Checksum {
    param(
        [string]$ArchivePath,
        [string]$ChecksumsPath,
        [string]$ExpectedName
    )
    $lines = [System.IO.File]::ReadAllLines($ChecksumsPath)
    $matchesCount = 0
    $expectedHash = ''

    foreach ($rawLine in $lines) {
        $line = $rawLine.TrimEnd("`r")
        if ([string]::IsNullOrEmpty($line)) { continue }
        $sep = $line.IndexOf('  ', [System.StringComparison]::Ordinal)
        if ($sep -lt 0) { continue }
        $hashPart = $line.Substring(0, $sep)
        $namePart = $line.Substring($sep + 2)
        if ($namePart -ceq $ExpectedName) {
            if (-not (Test-Hex64 $hashPart)) {
                Stop-Install "malformed SHA-256 entry for $ExpectedName in checksums file"
            }
            $matchesCount++
            if ($matchesCount -gt 1) {
                Stop-Install "duplicate or conflicting SHA-256 entries for $ExpectedName in checksums file"
            }
            $expectedHash = $hashPart.ToLowerInvariant()
        }
    }

    if ($matchesCount -ne 1) {
        Stop-Install "expected exactly 1 SHA-256 entry for $ExpectedName, found $matchesCount"
    }
    $actualHash = (Get-FileHash -Algorithm SHA256 -LiteralPath $ArchivePath).Hash.ToLowerInvariant()
    if (-not (Test-Hex64 $actualHash)) {
        Stop-Install "failed to compute valid SHA-256 digest for $ArchivePath"
    }
    if ($actualHash -cne $expectedHash) {
        Stop-Install "SHA-256 mismatch for $ExpectedName (expected $expectedHash, got $actualHash)"
    }
}

function Expand-VerifiedZip {
    param(
        [string]$ArchivePath,
        [string]$OutBinaryPath
    )
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $zip = $null
    try {
        try {
            $zip = [System.IO.Compression.ZipFile]::OpenRead($ArchivePath)
        } catch {
            Stop-Install "failed to open zip archive: $($_.Exception.Message)"
        }
        if ($zip.Entries.Count -ne 1) {
            Stop-Install "archive must contain exactly 1 entry (found $($zip.Entries.Count))"
        }
        $entry = $zip.Entries[0]
        $entryName = $entry.FullName
        if ($entryName -cne 'spoor.exe' -and $entryName -cne './spoor.exe') {
            Stop-Install "unexpected or unsafe entry in archive: $entryName (expected only spoor.exe)"
        }
        $unixType = (($entry.ExternalAttributes -shr 16) -band 0xF000)
        if ($unixType -eq 0xA000) {
            Stop-Install "archive entry must not be a symlink: $entryName"
        }
        if (($entry.ExternalAttributes -band 0x10) -ne 0) {
            Stop-Install "archive entry must be a regular file: $entryName"
        }

        $inStream = $entry.Open()
        try {
            $outStream = [System.IO.File]::Open($OutBinaryPath, [System.IO.FileMode]::CreateNew, [System.IO.FileAccess]::Write, [System.IO.FileShare]::None)
            try {
                $inStream.CopyTo($outStream)
            } finally {
                $outStream.Dispose()
            }
        } finally {
            $inStream.Dispose()
        }
    } finally {
        if ($null -ne $zip) { $zip.Dispose() }
    }
}

function Test-IsReparsePoint {
    param([string]$Path)
    if (-not (Test-Path -LiteralPath $Path)) { return $false }
    $attrs = [System.IO.File]::GetAttributes($Path)
    return (($attrs -band [System.IO.FileAttributes]::ReparsePoint) -ne 0)
}

function Add-ToUserPath {
    param([string]$DirPath)
    $normTarget = $DirPath.TrimEnd('\', '/').ToLowerInvariant()
    $userPath = [Environment]::GetEnvironmentVariable('Path', 'User')
    if ($null -eq $userPath) { $userPath = '' }
    $parts = @($userPath -split ';' | Where-Object { -not [string]::IsNullOrWhiteSpace($_) })
    $already = $false
    foreach ($p in $parts) {
        if ($p.TrimEnd('\', '/').ToLowerInvariant() -eq $normTarget) {
            $already = $true
            break
        }
    }
    if (-not $already) {
        $newUserPath = if ([string]::IsNullOrEmpty($userPath)) { $DirPath } else { "$userPath;$DirPath" }
        [Environment]::SetEnvironmentVariable('Path', $newUserPath, 'User')
        Write-Info "Added $DirPath to your User PATH."
    }

    $procParts = @($env:PATH -split ';' | Where-Object { -not [string]::IsNullOrWhiteSpace($_) })
    $inProc = $false
    foreach ($p in $procParts) {
        if ($p.TrimEnd('\', '/').ToLowerInvariant() -eq $normTarget) {
            $inProc = $true
            break
        }
    }
    if (-not $inProc) {
        $env:PATH = if ([string]::IsNullOrEmpty($env:PATH)) { $DirPath } else { "$DirPath;$env:PATH" }
    }
}

function Main {
    if ($Help) {
        Show-Usage
        return
    }

    Enable-Tls12

    $effVersion = if (-not [string]::IsNullOrEmpty($Version)) {
        $Version
    } elseif (-not [string]::IsNullOrEmpty($env:SPOOR_VERSION)) {
        $env:SPOOR_VERSION
    } else {
        'latest'
    }

    $effDir = if (-not [string]::IsNullOrEmpty($Dir)) {
        $Dir
    } elseif (-not [string]::IsNullOrEmpty($env:SPOOR_INSTALL_DIR)) {
        $env:SPOOR_INSTALL_DIR
    } elseif (-not [string]::IsNullOrEmpty($env:LOCALAPPDATA)) {
        Join-Path (Join-Path $env:LOCALAPPDATA 'Programs') 'spoor'
    } else {
        ''
    }

    $effRepo = if (-not [string]::IsNullOrEmpty($Repo)) {
        $Repo
    } elseif (-not [string]::IsNullOrEmpty($env:SPOOR_REPO)) {
        $env:SPOOR_REPO
    } else {
        'Zozi96/spoor'
    }

    $skipSetup = $NoSetup.IsPresent -or ($env:SPOOR_NO_SETUP -eq '1')
    $skipDaemon = $NoDaemon.IsPresent -or ($env:SPOOR_NO_DAEMON -eq '1')
    $skipPath = $NoPath.IsPresent -or ($env:SPOOR_NO_PATH -eq '1')

    if ([string]::IsNullOrEmpty($effDir)) {
        Stop-Install 'install directory is empty (set -Dir, $env:SPOOR_INSTALL_DIR, or $env:LOCALAPPDATA)'
    }
    if (-not (Test-RepoSlug $effRepo)) {
        Stop-Install "invalid repository slug: $effRepo"
    }

    $hasArchive = -not [string]::IsNullOrEmpty($Archive)
    $hasChecksums = -not [string]::IsNullOrEmpty($Checksums)
    if ($hasArchive -and -not $hasChecksums) { Stop-Install '-Archive requires -Checksums' }
    if (-not $hasArchive -and $hasChecksums) { Stop-Install '-Checksums requires -Archive' }

    if (-not $hasArchive -and -not (Test-IsWindowsHost)) {
        Stop-Install 'install.ps1 targets Windows x64; on macOS/Linux use install.sh'
    }

    if ($effVersion -ne 'latest') {
        if ($effVersion.StartsWith('v')) { $effVersion = $effVersion.Substring(1) }
        if (-not (Test-Semver $effVersion)) {
            Stop-Install "invalid version: $effVersion (expected X.Y.Z, vX.Y.Z, or latest)"
        }
    }

    $dest = Join-Path $effDir 'spoor.exe'
    if (Test-Path -LiteralPath $dest -PathType Container) {
        Stop-Install "destination $dest is an existing directory; refusing to overwrite"
    }

    $tmpDir = Join-Path ([System.IO.Path]::GetTempPath()) ("spoor-install-" + [guid]::NewGuid().ToString('N'))
    $tmpDest = ''
    New-Item -ItemType Directory -Force -Path $tmpDir | Out-Null

    try {
        $archivePath = ''
        $checksumsPath = ''
        $archiveName = ''

        if ($hasArchive) {
            if (-not (Test-Path -LiteralPath $Archive -PathType Leaf)) { Stop-Install "archive not found: $Archive" }
            if (-not (Test-Path -LiteralPath $Checksums -PathType Leaf)) { Stop-Install "checksums file not found: $Checksums" }
            $archiveName = [System.IO.Path]::GetFileName($Archive)
            $archivePath = Join-Path $tmpDir 'archive.zip'
            $checksumsPath = Join-Path $tmpDir 'SHA256SUMS.txt'
            [System.IO.File]::Copy((Resolve-Path -LiteralPath $Archive).Path, $archivePath, $true)
            [System.IO.File]::Copy((Resolve-Path -LiteralPath $Checksums).Path, $checksumsPath, $true)
        } else {
            $target = Get-WindowsTarget
            if ($effVersion -eq 'latest') {
                $effVersion = Resolve-LatestVersion $effRepo
            }
            $tag = "v$effVersion"
            $archiveName = "spoor-$effVersion-$target.zip"
            $baseUrl = "https://github.com/$effRepo/releases/download/$tag"
            $archivePath = Join-Path $tmpDir $archiveName
            $checksumsPath = Join-Path $tmpDir 'SHA256SUMS.txt'

            Write-Info "Downloading spoor $tag ($target)..."
            Save-ReleaseFile "$baseUrl/$archiveName" $archivePath $effRepo $tag $archiveName
            Save-ReleaseFile "$baseUrl/SHA256SUMS.txt" $checksumsPath $effRepo $tag 'SHA256SUMS.txt'
        }

        Assert-Checksum $archivePath $checksumsPath $archiveName

        $extractDir = Join-Path $tmpDir 'extract'
        New-Item -ItemType Directory -Force -Path $extractDir | Out-Null
        $extracted = Join-Path $extractDir 'spoor.exe'
        Expand-VerifiedZip $archivePath $extracted
        if (-not (Test-IsWindowsHost)) {
            & chmod 0755 $extracted
        }

        $stagedVersion = ''
        try {
            $stagedOut = & $extracted --version 2>$null
            if ($LASTEXITCODE -ne 0) { Stop-Install "extracted binary failed --version verification (exit $LASTEXITCODE)" }
            $stagedVersion = ([string]($stagedOut -join "`n")).Trim()
            if (-not $stagedVersion.StartsWith('spoor ')) {
                Stop-Install "extracted binary returned unexpected --version output: $stagedVersion"
            }
        } catch {
            Stop-Install "extracted binary failed to run: $($_.Exception.Message)"
        }

        New-Item -ItemType Directory -Force -Path $effDir | Out-Null
        if (Test-Path -LiteralPath $dest -PathType Container) {
            Stop-Install "destination $dest is an existing directory; refusing to overwrite"
        }

        $tmpDest = Join-Path $effDir (".spoor." + [guid]::NewGuid().ToString('N') + ".tmp")
        [System.IO.File]::Copy($extracted, $tmpDest, $true)

        if (Test-Path -LiteralPath $dest) {
            if (Test-IsReparsePoint $dest) {
                # Remove the symlink itself without modifying its target.
                [System.IO.File]::Delete($dest)
                [System.IO.File]::Move($tmpDest, $dest)
                $tmpDest = ''
            } else {
                # Stop any running daemon before swapping the image on Windows.
                try { & $dest daemon stop 2>$null | Out-Null } catch { }
                $oldDest = Join-Path $effDir (".spoor.old." + [guid]::NewGuid().ToString('N'))
                [System.IO.File]::Move($dest, $oldDest)
                try {
                    [System.IO.File]::Move($tmpDest, $dest)
                    $tmpDest = ''
                } catch {
                    try { [System.IO.File]::Move($oldDest, $dest) } catch { }
                    throw
                }
                try { [System.IO.File]::Delete($oldDest) } catch { }
            }
        } else {
            [System.IO.File]::Move($tmpDest, $dest)
            $tmpDest = ''
        }

        $installedOut = & $dest --version 2>$null
        if ($LASTEXITCODE -ne 0) {
            Stop-Install "installed binary failed to run: $dest --version"
        }
        $installedVersion = ([string]($installedOut -join "`n")).Trim()
        Write-Info "Installed $installedVersion to $dest"

        if (-not $skipPath -and (Test-IsWindowsHost)) {
            Add-ToUserPath $effDir
        }

        if (-not $skipSetup) {
            Write-Info ''
            & $dest setup
            if ($LASTEXITCODE -ne 0) {
                Write-Warn "warning: agent auto-setup reported an issue; re-run '$dest setup' or '$dest doctor' to inspect"
            }
        }

        if (-not $skipDaemon) {
            Write-Info ''
            & $dest daemon start
            if ($LASTEXITCODE -ne 0) {
                Write-Warn "warning: failed to start spoor daemon; run '$dest daemon start' to retry"
            }
        }
    } finally {
        if (-not [string]::IsNullOrEmpty($tmpDest) -and (Test-Path -LiteralPath $tmpDest)) {
            try { Remove-Item -LiteralPath $tmpDest -Force -ErrorAction SilentlyContinue } catch { }
        }
        if (Test-Path -LiteralPath $tmpDir) {
            try { Remove-Item -LiteralPath $tmpDir -Recurse -Force -ErrorAction SilentlyContinue } catch { }
        }
    }
}

Main
