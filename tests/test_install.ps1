#!/usr/bin/env pwsh
# Offline end-to-end tests for install.ps1.
# Usage: pwsh -File tests/test_install.ps1 [./spoor.exe]
param(
    [string]$Bin = ''
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$RepoRoot = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$Installer = Join-Path $RepoRoot 'install.ps1'

if ([string]::IsNullOrEmpty($Bin)) {
    $Bin = if ($PSVersionTable.PSVersion.Major -lt 6 -or $IsWindows) {
        Join-Path $RepoRoot 'spoor.exe'
    } else {
        Join-Path $RepoRoot 'spoor'
    }
}
$Bin = (Resolve-Path -LiteralPath $Bin).Path
if (-not (Test-Path -LiteralPath $Bin -PathType Leaf)) { throw "missing binary: $Bin" }
if (-not (Test-Path -LiteralPath $Installer -PathType Leaf)) { throw "missing installer: $Installer" }

$ExpectedVersion = ([string]((& $Bin --version) -join "`n")).Trim()
if (-not $ExpectedVersion.StartsWith('spoor ')) { throw "unexpected --version output: $ExpectedVersion" }

$Work = Join-Path ([System.IO.Path]::GetTempPath()) ("spoor-ps-install-test-" + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Force -Path $Work | Out-Null

$script:Fail = 0
function Pass { param([string]$Name) Write-Output "ok   $Name" }
function Fail { param([string]$Name) Write-Output "FAIL $Name"; $script:Fail = 1 }

function Get-Sha256Lower {
    param([string]$Path)
    return (Get-FileHash -Algorithm SHA256 -LiteralPath $Path).Hash.ToLowerInvariant()
}

function New-ZipFromEntries {
    param(
        [string]$ZipPath,
        [array]$Entries
    )
    Add-Type -AssemblyName System.IO.Compression
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    if (Test-Path -LiteralPath $ZipPath) { Remove-Item -LiteralPath $ZipPath -Force }
    $fs = [System.IO.File]::Open($ZipPath, [System.IO.FileMode]::CreateNew, [System.IO.FileAccess]::Write, [System.IO.FileShare]::None)
    try {
        $zip = New-Object System.IO.Compression.ZipArchive($fs, [System.IO.Compression.ZipArchiveMode]::Create, $false)
        try {
            foreach ($spec in $Entries) {
                $entry = $zip.CreateEntry($spec.Name)
                if ($spec.ContainsKey('ExternalAttributes')) {
                    $entry.ExternalAttributes = [int]$spec.ExternalAttributes
                }
                $s = $entry.Open()
                try {
                    if ($spec.ContainsKey('SourceFile')) {
                        $inFs = [System.IO.File]::OpenRead($spec.SourceFile)
                        try { $inFs.CopyTo($s) } finally { $inFs.Dispose() }
                    } else {
                        $bytes = [System.Text.Encoding]::UTF8.GetBytes([string]$spec.Text)
                        $s.Write($bytes, 0, $bytes.Length)
                    }
                } finally {
                    $s.Dispose()
                }
            }
        } finally {
            $zip.Dispose()
        }
    } finally {
        $fs.Dispose()
    }
}

function Invoke-Installer {
    param(
        [string[]]$ArgsList,
        [hashtable]$EnvOverrides = @{}
    )
    $pwshExe = (Get-Process -Id $PID).Path
    $psi = New-Object System.Diagnostics.ProcessStartInfo
    $psi.FileName = $pwshExe
    $psi.UseShellExecute = $false
    $psi.RedirectStandardOutput = $true
    $psi.RedirectStandardError = $true

    $fullArgs = @('-NoProfile', '-NonInteractive', '-File', $Installer) + $ArgsList
    if ($psi.PSObject.Properties['ArgumentList']) {
        foreach ($a in $fullArgs) { [void]$psi.ArgumentList.Add($a) }
    } else {
        $escaped = $fullArgs | ForEach-Object { '"' + ($_ -replace '"', '\"') + '"' }
        $psi.Arguments = $escaped -join ' '
    }

    foreach ($k in $EnvOverrides.Keys) {
        if ($null -eq $EnvOverrides[$k]) {
            if ($psi.Environment.ContainsKey($k)) { [void]$psi.Environment.Remove($k) }
        } else {
            $psi.Environment[$k] = [string]$EnvOverrides[$k]
        }
    }

    $proc = [System.Diagnostics.Process]::Start($psi)
    $stdout = $proc.StandardOutput.ReadToEnd()
    $stderr = $proc.StandardError.ReadToEnd()
    $proc.WaitForExit()
    return [pscustomobject]@{
        ExitCode = $proc.ExitCode
        StdOut   = $stdout
        StdErr   = $stderr
    }
}

# Save & isolate environment for all sub-invocations.
$HomeDir = Join-Path $Work 'home'
$StateDir = Join-Path $Work 'state'
$RtDir = Join-Path $Work 'rt'
$CacheDir = Join-Path $Work 'cache'
$LocalAppData = Join-Path $Work 'localappdata'
New-Item -ItemType Directory -Force -Path $HomeDir, $StateDir, $RtDir, $CacheDir, $LocalAppData | Out-Null

$BaseEnv = @{
    # Windows sets no HOME: setup has to do without it.
    'HOME'              = $null
    'USERPROFILE'       = $HomeDir
    'LOCALAPPDATA'      = $LocalAppData
    'SPOOR_STATE_DIR'   = $StateDir
    'SPOOR_RUNTIME_DIR' = $RtDir
    'SPOOR_CACHE_DIR'   = $CacheDir
    'XDG_CACHE_HOME'    = $CacheDir
    'XDG_CONFIG_HOME'   = (Join-Path $HomeDir '.config')
    'CLAUDE_CONFIG_DIR' = $null
    'CLAUDE_PROJECT_DIR'= $null
    'CODEX_HOME'        = $null
    'GROK_HOME'         = $null
    'HERMES_HOME'       = $null
    'XDG_STATE_HOME'    = $null
    'SPOOR_VERSION'     = $null
    'SPOOR_INSTALL_DIR' = $null
    'SPOOR_REPO'        = $null
    'SPOOR_NO_SETUP'    = $null
    'SPOOR_NO_DAEMON'   = $null
    'SPOOR_NO_PATH'     = $null
}

$SavedRt = $env:SPOOR_RUNTIME_DIR
$env:SPOOR_RUNTIME_DIR = $RtDir

try {
    # Prepare valid zip containing only spoor.exe.
    $GoodZip = Join-Path $Work 'spoor-test-windows-x86_64.zip'
    New-ZipFromEntries $GoodZip @(@{ Name = 'spoor.exe'; SourceFile = $Bin })
    $GoodHash = Get-Sha256Lower $GoodZip
    $GoodSums = Join-Path $Work 'SHA256SUMS.txt'
    [System.IO.File]::WriteAllText($GoodSums, "$GoodHash  $(Split-Path -Leaf $GoodZip)`n")

    # 1. Happy-path install starts daemon by default and leaves no temp files.
    $Dest1 = Join-Path $Work 'bin1'
    $r1 = Invoke-Installer @('-Archive', $GoodZip, '-Checksums', $GoodSums, '-Dir', $Dest1, '-NoPath') $BaseEnv
    $exe1 = Join-Path $Dest1 'spoor.exe'
    $ver1 = if (Test-Path -LiteralPath $exe1) { ([string]((& $exe1 --version) -join "`n")).Trim() } else { '' }
    $dstat1 = if (Test-Path -LiteralPath $exe1) { & $exe1 daemon status 2>$null | Out-Null; $LASTEXITCODE } else { 1 }
    $leftovers1 = @(Get-ChildItem -LiteralPath $Dest1 -Force -ErrorAction SilentlyContinue | Where-Object { $_.Name -like '.spoor.*' })
    if ($r1.ExitCode -eq 0 -and $ver1 -eq $ExpectedVersion -and $dstat1 -eq 0 -and $leftovers1.Count -eq 0) {
        Pass 'happy path install starts daemon by default'
    } else {
        Write-Output "  rc=$($r1.ExitCode) ver=$ver1 dstat=$dstat1 stderr=$($r1.StdErr)"
        Fail 'happy path install starts daemon by default'
    }

    # 2. Re-install over an existing binary replaces it cleanly.
    $r2 = Invoke-Installer @('-Archive', $GoodZip, '-Checksums', $GoodSums, '-Dir', $Dest1, '-NoPath') $BaseEnv
    $ver2 = ([string]((& $exe1 --version) -join "`n")).Trim()
    $leftovers2 = @(Get-ChildItem -LiteralPath $Dest1 -Force | Where-Object { $_.Name -like '.spoor.*' })
    if ($r2.ExitCode -eq 0 -and $ver2 -eq $ExpectedVersion -and $leftovers2.Count -eq 0) {
        Pass 're-install over existing binary'
    } else {
        Fail 're-install over existing binary'
    }

    # 3. Corrupted SHA-256 fails closed without creating destination binary.
    $BadSums = Join-Path $Work 'bad.sums'
    [System.IO.File]::WriteAllText($BadSums, ("0" * 64) + "  $(Split-Path -Leaf $GoodZip)`n")
    $Dest3 = Join-Path $Work 'bin3'
    $r3 = Invoke-Installer @('-Archive', $GoodZip, '-Checksums', $BadSums, '-Dir', $Dest3, '-NoPath') $BaseEnv
    if ($r3.ExitCode -ne 0 -and -not (Test-Path -LiteralPath (Join-Path $Dest3 'spoor.exe'))) {
        Pass 'corrupted checksum rejected'
    } else {
        Fail 'corrupted checksum rejected'
    }

    # 4. Missing checksum entry fails closed.
    $EmptySums = Join-Path $Work 'empty.sums'
    [System.IO.File]::WriteAllText($EmptySums, '')
    $Dest4 = Join-Path $Work 'bin4'
    $r4 = Invoke-Installer @('-Archive', $GoodZip, '-Checksums', $EmptySums, '-Dir', $Dest4, '-NoPath') $BaseEnv
    if ($r4.ExitCode -ne 0 -and -not (Test-Path -LiteralPath (Join-Path $Dest4 'spoor.exe'))) {
        Pass 'missing checksum entry rejected'
    } else {
        Fail 'missing checksum entry rejected'
    }

    # 5. Duplicate checksum entries fail closed.
    $DupSums = Join-Path $Work 'dup.sums'
    [System.IO.File]::WriteAllText($DupSums, "$GoodHash  $(Split-Path -Leaf $GoodZip)`n" + ("0" * 64) + "  $(Split-Path -Leaf $GoodZip)`n")
    $Dest5 = Join-Path $Work 'bin5'
    $r5 = Invoke-Installer @('-Archive', $GoodZip, '-Checksums', $DupSums, '-Dir', $Dest5, '-NoPath') $BaseEnv
    if ($r5.ExitCode -ne 0 -and -not (Test-Path -LiteralPath (Join-Path $Dest5 'spoor.exe'))) {
        Pass 'duplicate checksum entries rejected'
    } else {
        Fail 'duplicate checksum entries rejected'
    }

    # 6. Path traversal zip entry (../spoor.exe) is rejected.
    $TravZip = Join-Path $Work 'traversal.zip'
    New-ZipFromEntries $TravZip @(@{ Name = '../spoor.exe'; Text = 'evil' })
    $TravSums = Join-Path $Work 'trav.sums'
    [System.IO.File]::WriteAllText($TravSums, "$(Get-Sha256Lower $TravZip)  traversal.zip`n")
    $Dest6 = Join-Path $Work 'bin6'
    $r6 = Invoke-Installer @('-Archive', $TravZip, '-Checksums', $TravSums, '-Dir', $Dest6, '-NoPath') $BaseEnv
    if ($r6.ExitCode -ne 0 -and -not (Test-Path -LiteralPath (Join-Path $Dest6 'spoor.exe'))) {
        Pass 'path traversal entry rejected'
    } else {
        Fail 'path traversal entry rejected'
    }

    # 7. Extra entry alongside spoor.exe is rejected.
    $ExtraZip = Join-Path $Work 'extra.zip'
    New-ZipFromEntries $ExtraZip @(
        @{ Name = 'spoor.exe'; SourceFile = $Bin },
        @{ Name = 'extra.txt'; Text = 'extra' }
    )
    $ExtraSums = Join-Path $Work 'extra.sums'
    [System.IO.File]::WriteAllText($ExtraSums, "$(Get-Sha256Lower $ExtraZip)  extra.zip`n")
    $Dest7 = Join-Path $Work 'bin7'
    $r7 = Invoke-Installer @('-Archive', $ExtraZip, '-Checksums', $ExtraSums, '-Dir', $Dest7, '-NoPath') $BaseEnv
    if ($r7.ExitCode -ne 0 -and -not (Test-Path -LiteralPath (Join-Path $Dest7 'spoor.exe'))) {
        Pass 'extra archive entry rejected'
    } else {
        Fail 'extra archive entry rejected'
    }

    # 8. Symlink zip entry (Unix mode 0120777) is rejected.
    $SymZip = Join-Path $Work 'symlink.zip'
    New-ZipFromEntries $SymZip @(@{ Name = 'spoor.exe'; Text = '/bin/sh'; ExternalAttributes = (0xA1FF -shl 16) })
    $SymSums = Join-Path $Work 'sym.sums'
    [System.IO.File]::WriteAllText($SymSums, "$(Get-Sha256Lower $SymZip)  symlink.zip`n")
    $Dest8 = Join-Path $Work 'bin8'
    $r8 = Invoke-Installer @('-Archive', $SymZip, '-Checksums', $SymSums, '-Dir', $Dest8, '-NoPath') $BaseEnv
    if ($r8.ExitCode -ne 0 -and -not (Test-Path -LiteralPath (Join-Path $Dest8 'spoor.exe'))) {
        Pass 'symlink zip entry rejected'
    } else {
        Fail 'symlink zip entry rejected'
    }

    # 9. Existing directory at destination is refused.
    $Dest9 = Join-Path $Work 'bin9'
    New-Item -ItemType Directory -Force -Path (Join-Path $Dest9 'spoor.exe') | Out-Null
    $r9 = Invoke-Installer @('-Archive', $GoodZip, '-Checksums', $GoodSums, '-Dir', $Dest9, '-NoPath') $BaseEnv
    if ($r9.ExitCode -ne 0 -and (Test-Path -LiteralPath (Join-Path $Dest9 'spoor.exe') -PathType Container)) {
        Pass 'existing directory destination refused'
    } else {
        Fail 'existing directory destination refused'
    }

    # 10. Invalid -Version and -Repo values are rejected.
    $r10a = Invoke-Installer @('-Version', '../0.3.0', '-Dir', (Join-Path $Work 'b10a'), '-NoPath') $BaseEnv
    $r10b = Invoke-Installer @('-Version', 'foo', '-Dir', (Join-Path $Work 'b10b'), '-NoPath') $BaseEnv
    $r10c = Invoke-Installer @('-Repo', '../bad', '-Dir', (Join-Path $Work 'b10c'), '-NoPath') $BaseEnv
    if ($r10a.ExitCode -ne 0 -and $r10b.ExitCode -ne 0 -and $r10c.ExitCode -ne 0) {
        Pass 'invalid version and repo rejected'
    } else {
        Fail 'invalid version and repo rejected'
    }

    # 11. SPOOR_INSTALL_DIR environment variable is respected.
    $Dest11 = Join-Path $Work 'envbin'
    $env11 = $BaseEnv.Clone()
    $env11['SPOOR_INSTALL_DIR'] = $Dest11
    $r11 = Invoke-Installer @('-Archive', $GoodZip, '-Checksums', $GoodSums, '-NoSetup', '-NoDaemon', '-NoPath') $env11
    $exe11 = Join-Path $Dest11 'spoor.exe'
    if ($r11.ExitCode -eq 0 -and (Test-Path -LiteralPath $exe11 -PathType Leaf) -and (([string]((& $exe11 --version) -join "`n")).Trim() -eq $ExpectedVersion)) {
        Pass 'SPOOR_INSTALL_DIR respected'
    } else {
        Fail 'SPOOR_INSTALL_DIR respected'
    }

    # 12. -NoSetup skips agent auto-configuration.
    $NoSetupHome = Join-Path $Work 'home_nosetup'
    $NoSetupState = Join-Path $Work 'state_nosetup'
    New-Item -ItemType Directory -Force -Path (Join-Path $NoSetupHome '.claude'), $NoSetupState | Out-Null
    $env12 = $BaseEnv.Clone()
    $env12['HOME'] = $NoSetupHome
    $env12['USERPROFILE'] = $NoSetupHome
    $env12['SPOOR_STATE_DIR'] = $NoSetupState
    $Dest12 = Join-Path $Work 'bin12'
    $r12 = Invoke-Installer @('-Archive', $GoodZip, '-Checksums', $GoodSums, '-Dir', $Dest12, '-NoSetup', '-NoDaemon', '-NoPath') $env12
    if ($r12.ExitCode -eq 0 -and -not (Test-Path -LiteralPath (Join-Path $NoSetupHome '.claude.json')) -and -not (Test-Path -LiteralPath (Join-Path $NoSetupState 'integrations.json'))) {
        Pass '-NoSetup skips agent auto-configuration'
    } else {
        Fail '-NoSetup skips agent auto-configuration'
    }

    # 13. -NoDaemon and SPOOR_NO_DAEMON=1 skip starting the background daemon.
    $NoDaemonRt = Join-Path $Work 'rt_nodaemon'
    New-Item -ItemType Directory -Force -Path $NoDaemonRt | Out-Null
    $env13a = $BaseEnv.Clone()
    $env13a['SPOOR_RUNTIME_DIR'] = $NoDaemonRt
    $Dest13a = Join-Path $Work 'bin13a'
    $r13a = Invoke-Installer @('-Archive', $GoodZip, '-Checksums', $GoodSums, '-Dir', $Dest13a, '-NoSetup', '-NoDaemon', '-NoPath') $env13a

    $env13b = $env13a.Clone()
    $env13b['SPOOR_NO_DAEMON'] = '1'
    $Dest13b = Join-Path $Work 'bin13b'
    $r13b = Invoke-Installer @('-Archive', $GoodZip, '-Checksums', $GoodSums, '-Dir', $Dest13b, '-NoSetup', '-NoPath') $env13b

    $prevRt = $env:SPOOR_RUNTIME_DIR
    $env:SPOOR_RUNTIME_DIR = $NoDaemonRt
    & (Join-Path $Dest13b 'spoor.exe') daemon status 2>$null | Out-Null
    $dstat13 = $LASTEXITCODE
    $env:SPOOR_RUNTIME_DIR = $prevRt

    if ($r13a.ExitCode -eq 0 -and $r13b.ExitCode -eq 0 -and $dstat13 -ne 0) {
        Pass '-NoDaemon and SPOOR_NO_DAEMON=1 skip daemon startup'
    } else {
        Fail '-NoDaemon and SPOOR_NO_DAEMON=1 skip daemon startup'
    }

    # 14. -Help prints usage and exits 0.
    $r14 = Invoke-Installer @('-Help') $BaseEnv
    if ($r14.ExitCode -eq 0 -and $r14.StdOut -match 'usage: install\.ps1') {
        Pass '-Help prints usage and exits 0'
    } else {
        Fail '-Help prints usage and exits 0'
    }
} finally {
    try { & $Bin daemon stop 2>$null | Out-Null } catch { }
    $env:SPOOR_RUNTIME_DIR = $SavedRt
    Remove-Item -LiteralPath $Work -Recurse -Force -ErrorAction SilentlyContinue
}

if ($script:Fail -eq 0) {
    Write-Output 'ALL POWERSHELL INSTALL TESTS PASSED'
    exit 0
} else {
    Write-Output 'POWERSHELL INSTALL TESTS FAILED'
    exit 1
}
