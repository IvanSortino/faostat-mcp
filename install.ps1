# Install the `fs` FAOSTAT CLI (with its MCP server) on Windows (PowerShell 5.1+ / 7+).
#   .\install.ps1
# If script execution is blocked:
#   powershell -ExecutionPolicy Bypass -File .\install.ps1
# Python venv: $env:FS_HOME\venv (default %LOCALAPPDATA%\fs-cli\venv).
# Command dir: $env:FS_INSTALL_DIR (default %LOCALAPPDATA%\fs-cli\bin).
# AI agents: in a terminal you are asked which ones get the MCP server; without one, all detected.
#   $env:FS_MCP_AGENTS = "none" (CLI only), "claude-code", "claude-desktop", a comma list, or "all".
# $env:NO_COLOR = "1" disables colours. pip output goes to a log, shown only when a step fails.

$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot

$UseColor = -not [bool]$env:NO_COLOR
$Log = Join-Path ([IO.Path]::GetTempPath()) "fs-install.$PID.log"
Set-Content -Path $Log -Value '' -Encoding UTF8
$StartTime = Get-Date

function Write-Col {
    param([string]$Text, [string]$Color = '', [switch]$NoNewline)
    if ($UseColor -and $Color) {
        Write-Host $Text -ForegroundColor $Color -NoNewline:$NoNewline
    } else {
        Write-Host $Text -NoNewline:$NoNewline
    }
}

function Write-Row {
    param([string]$Mark, [string]$MarkColor, [string]$Label, [string]$Detail, [string]$DetailColor = '')
    Write-Host '  ' -NoNewline
    Write-Col $Mark $MarkColor -NoNewline
    Write-Host (' {0,-15} ' -f $Label) -NoNewline
    Write-Col $Detail $DetailColor
}

function Write-Ok   { param([string]$Label, [string]$Detail) Write-Row '+' 'Green'    $Label $Detail }
function Write-Warn { param([string]$Label, [string]$Detail) Write-Row '!' 'Yellow'   $Label $Detail }
function Write-Skip { param([string]$Label, [string]$Detail) Write-Row '-' 'DarkGray' $Label $Detail 'DarkGray' }

function Die {
    param([string]$Label, [string]$Reason, [string]$Fix)
    Write-Row 'x' 'Red' $Label $Reason 'Red'
    if ((Test-Path $Log) -and ((Get-Item $Log).Length -gt 0)) {
        Write-Host ''
        Write-Col "  Last lines of ${Log}:" 'DarkGray'
        Get-Content $Log -Tail 15 | ForEach-Object { Write-Host "    $_" }
    }
    Write-Host ''
    Write-Col "  $Fix" 'White'
    Write-Host ''
    exit 1
}

function Format-Arg {
    param([string]$Value)
    if ($Value -eq '') { return '""' }
    if ($Value -notmatch '[\s"]') { return $Value }
    $escaped = $Value -replace '(\\*)"', '$1$1\"'
    $escaped = $escaped -replace '(\\+)$', '$1$1'
    return '"' + $escaped + '"'
}

function Invoke-Capture {
    param([string]$FilePath, [string[]]$Arguments = @())
    $psi = New-Object System.Diagnostics.ProcessStartInfo
    $psi.FileName = $FilePath
    $psi.Arguments = (($Arguments | ForEach-Object { Format-Arg $_ }) -join ' ')
    $psi.WorkingDirectory = (Get-Location).Path
    $psi.UseShellExecute = $false
    $psi.RedirectStandardOutput = $true
    $psi.RedirectStandardError = $true
    $psi.StandardOutputEncoding = New-Object System.Text.UTF8Encoding($false)
    $psi.StandardErrorEncoding = New-Object System.Text.UTF8Encoding($false)
    $proc = New-Object System.Diagnostics.Process
    $proc.StartInfo = $psi
    [void]$proc.Start()
    $stdoutTask = $proc.StandardOutput.ReadToEndAsync()
    $stderrTask = $proc.StandardError.ReadToEndAsync()
    $proc.WaitForExit()
    $stdout = $stdoutTask.GetAwaiter().GetResult()
    $stderr = $stderrTask.GetAwaiter().GetResult()
    return [pscustomobject]@{
        ExitCode = $proc.ExitCode
        StdOut   = $stdout
        StdErr   = $stderr
    }
}

function Invoke-Logged {
    param([string]$FilePath, [string[]]$Arguments = @())
    $res = Invoke-Capture -FilePath $FilePath -Arguments $Arguments
    if ($res.StdOut) { Add-Content -Path $Log -Value $res.StdOut -Encoding UTF8 }
    if ($res.StdErr) { Add-Content -Path $Log -Value $res.StdErr -Encoding UTF8 }
    return ($res.ExitCode -eq 0)
}

Write-Host ''
Write-Host '  ' -NoNewline
Write-Col 'fs' 'White' -NoNewline
Write-Col ' - FAOSTAT CLI + MCP installer' 'DarkGray'
Write-Host ''

# -- 1. Python -----------------------------------------------------------------
$PyExe = $null
$PyVer = $null
$TooOldVer = $null
$ProbeCode = 'import platform, sys; print(platform.python_version()); print(sys.executable); sys.exit(0 if sys.version_info >= (3, 10) else 2)'

$Candidates = @()
if ($env:PYTHON) {
    $Candidates += ,@($env:PYTHON, @())
} else {
    $Candidates += ,@('py', @('-3'))
    $Candidates += ,@('python', @())
    $Candidates += ,@('python3', @())
}

foreach ($cand in $Candidates) {
    $cmdName = $cand[0]
    $prefix = $cand[1]
    $found = Get-Command $cmdName -ErrorAction SilentlyContinue
    if (-not $found) { continue }
    try {
        $probe = Invoke-Capture -FilePath $found.Source -Arguments ($prefix + @('-c', $ProbeCode))
    } catch {
        continue
    }
    $lines = @($probe.StdOut -split "`r?`n" | Where-Object { $_ -ne '' })
    if ($probe.ExitCode -eq 0 -and $lines.Count -ge 2) {
        $PyVer = $lines[0].Trim()
        $PyExe = $lines[1].Trim()
        break
    }
    if ($probe.ExitCode -eq 2 -and $lines.Count -ge 1 -and -not $TooOldVer) {
        $TooOldVer = $lines[0].Trim()
    }
}

if (-not $PyExe) {
    if ($TooOldVer) {
        Die 'Python' "$TooOldVer is too old (needs 3.10+)" 'Install Python 3.10+ (https://www.python.org/downloads/), or set $env:PYTHON = "C:\path\to\python.exe"'
    }
    $wanted = if ($env:PYTHON) { $env:PYTHON } else { 'python' }
    Die 'Python' "$wanted not found" 'Install Python 3.10+ (https://www.python.org/downloads/), or set $env:PYTHON = "C:\path\to\python.exe"'
}
Write-Ok 'Python' "$PyVer  $PyExe"

# -- 2. Virtualenv -------------------------------------------------------------
$BaseDir = if ($env:LOCALAPPDATA) { $env:LOCALAPPDATA } else { Join-Path $HOME 'AppData\Local' }
$HomeDir = if ($env:FS_HOME) { $env:FS_HOME } else { Join-Path $BaseDir 'fs-cli' }
$Venv = Join-Path $HomeDir 'venv'
$VenvPython = Join-Path $Venv 'Scripts\python.exe'
$VenvFs = Join-Path $Venv 'Scripts\fs.exe'

if (Test-Path $VenvPython) {
    Write-Ok 'Virtualenv' "$Venv  reused"
} else {
    if (-not (Invoke-Logged -FilePath $PyExe -Arguments @('-m', 'venv', $Venv))) {
        Die 'Virtualenv' "could not create $Venv" 'Check the error above, then re-run .\install.ps1'
    }
    Write-Ok 'Virtualenv' "$Venv  created"
}

# -- 3. Dependencies + fs itself -----------------------------------------------
$DepStart = Get-Date
$DepsOk = (Invoke-Logged -FilePath $VenvPython -Arguments @('-m', 'pip', 'install', '--upgrade', 'pip')) -and
          (Invoke-Logged -FilePath $VenvPython -Arguments @('-m', 'pip', 'install', '.'))
if (-not $DepsOk) {
    Die 'Dependencies' 'pip install failed' 'Fix the error above (network / proxy?), then re-run .\install.ps1'
}
$DepSec = [int]((Get-Date) - $DepStart).TotalSeconds
Write-Ok 'Dependencies' "installed  ${DepSec}s"

if (-not (Invoke-Logged -FilePath $VenvPython -Arguments @('-m', 'pip', 'install', '--no-deps', '--force-reinstall', '.'))) {
    Die 'fs' 'build failed' 'Fix the error above, then re-run .\install.ps1'
}

$VerRes = Invoke-Capture -FilePath $VenvFs -Arguments @('--version')
if ($VerRes.ExitCode -ne 0) {
    if ($VerRes.StdErr) { Add-Content -Path $Log -Value $VerRes.StdErr -Encoding UTF8 }
    Die 'fs' 'installed but does not run' "Re-run .\install.ps1; if it persists, delete $HomeDir and retry"
}
$Version = ($VerRes.StdOut.Trim() -replace '^fs\s+', '')
$Sha = 'checkout'
$GitCmd = Get-Command git -ErrorAction SilentlyContinue
if ($GitCmd) {
    $GitRes = Invoke-Capture -FilePath $GitCmd.Source -Arguments @('rev-parse', '--short', 'HEAD')
    if ($GitRes.ExitCode -eq 0 -and $GitRes.StdOut.Trim()) {
        $Sha = $GitRes.StdOut.Trim()
    }
}
$RepoName = Split-Path -Leaf (Get-Location).Path
Write-Ok 'fs' "$Version  from $RepoName/ ($Sha)"

# -- 4. Command on PATH --------------------------------------------------------
$Dest = if ($env:FS_INSTALL_DIR) { $env:FS_INSTALL_DIR } else { Join-Path $HomeDir 'bin' }
$Target = Join-Path $Dest 'fs.exe'

if ((Test-Path $Target) -and $env:FS_INSTALL_DIR) {
    $Existing = Invoke-Capture -FilePath $Target -Arguments @('--version')
    if ($Existing.ExitCode -ne 0 -or $Existing.StdOut.Trim() -notmatch '^fs\s') {
        Die 'Command' "$Target exists and is not fs" 'Remove it, or install elsewhere: $env:FS_INSTALL_DIR = "$env:LOCALAPPDATA\fs-cli\bin"; .\install.ps1'
    }
}

New-Item -ItemType Directory -Force -Path $Dest | Out-Null
try {
    Copy-Item -Force -Path $VenvFs -Destination $Target
} catch {
    Die 'Command' "could not update $Target ($($_.Exception.Message))" 'Close Claude Desktop or any running fs process, then re-run .\install.ps1'
}
Write-Ok 'Command' $Target

function Split-PathList {
    param([string]$Value)
    if (-not $Value) { return @() }
    return @($Value -split ';' | ForEach-Object { $_.Trim().TrimEnd('\') } | Where-Object { $_ -ne '' })
}

$NormDest = $Dest.TrimEnd('\')
$ProcEntries = @(Split-PathList $env:Path)
$UserPath = [Environment]::GetEnvironmentVariable('Path', 'User')
$UserEntries = @(Split-PathList $UserPath)
$RestartShell = $false

if ($ProcEntries -contains $NormDest) {
    Write-Ok 'PATH' "$Dest  already on PATH"
} else {
    if ($UserEntries -notcontains $NormDest) {
        $NewUserPath = if ($UserPath) { "$UserPath;$Dest" } else { $Dest }
        [Environment]::SetEnvironmentVariable('Path', $NewUserPath, 'User')
        Write-Warn 'PATH' "added $Dest to user PATH"
    } else {
        Write-Warn 'PATH' "$Dest is in user PATH, not in this shell yet"
    }
    $env:Path = "$Dest;$env:Path"
    $RestartShell = $true
}

# -- 5. MCP agents -------------------------------------------------------------
# FS_MCP_AGENTS wins; otherwise a terminal gets a menu, and a non-interactive run takes all detected.
$Agents = $env:FS_MCP_AGENTS
$SkipReason = 'FS_MCP_AGENTS=none'
$ListRes = Invoke-Capture -FilePath $Target -Arguments @('mcp', 'list', '--command', $Target)
if ($ListRes.StdErr) { Add-Content -Path $Log -Value $ListRes.StdErr -Encoding UTF8 }
$ListLines = if ($ListRes.ExitCode -eq 0) {
    @($ListRes.StdOut -split "`r?`n" | Where-Object { $_ -ne '' })
} else {
    @()
}

if (-not $Agents -and $ListLines.Count -eq 0) {
    $Agents = 'none'
    $SkipReason = 'no Claude Code or Claude Desktop found; later: fs mcp install --agent <id>'
} elseif (-not $Agents -and (-not [Console]::IsInputRedirected)) {
    Write-Row '?' 'White' 'MCP agents' 'which agents should run the faostat MCP server?'
    $Entries = @()
    $idx = 0
    foreach ($line in $ListLines) {
        $parts = $line -split "`t", 3
        $idx++
        $Entries += [pscustomobject]@{ Id = $parts[0]; Name = $parts[1]; Status = $parts[2] }
        $stColor = if ($parts[2] -eq 'registered') { 'Green' } else { 'DarkGray' }
        Write-Host '      ' -NoNewline
        Write-Col "$idx" 'White' -NoNewline
        Write-Host ('  {0,-15} ' -f $parts[1]) -NoNewline
        Write-Col $parts[2] $stColor
    }
    while ($true) {
        Write-Host '    numbers (e.g. 1 2), a = all, n = none [a]: ' -NoNewline
        $answer = [Console]::ReadLine()
        if ($null -eq $answer) {
            Write-Host ''
            $Agents = 'none'
            $SkipReason = 'none chosen; later: fs mcp install'
            break
        }
        $trimmed = $answer.Trim()
        if ($trimmed -eq '' -or $trimmed -match '^(a|all)$') {
            $Agents = 'all'
            break
        }
        if ($trimmed -match '^(n|none)$') {
            $Agents = 'none'
            $SkipReason = 'none chosen; later: fs mcp install'
            break
        }
        $tokens = @($trimmed -split '[,\s]+' | Where-Object { $_ -ne '' })
        $chosen = @()
        $valid = $tokens.Count -gt 0
        foreach ($tok in $tokens) {
            $num = 0
            if ([int]::TryParse($tok, [ref]$num) -and $num -ge 1 -and $num -le $Entries.Count) {
                $chosen += $Entries[$num - 1].Id
            } else {
                $valid = $false
                break
            }
        }
        if ($valid -and $chosen.Count -gt 0) {
            $Agents = ($chosen -join ',')
            break
        }
        Write-Warn '' "enter numbers from 1 to $($Entries.Count), a or n"
    }
} elseif (-not $Agents) {
    $Agents = 'all'
}

if ($Agents -eq 'none') {
    Write-Skip 'MCP agents' "skipped ($SkipReason)"
} else {
    $InstRes = Invoke-Capture -FilePath $Target -Arguments @('mcp', 'install', '--agent', $Agents, '--command', $Target)
    foreach ($line in ($InstRes.StdOut -split "`r?`n")) {
        if (-not $line) { continue }
        $sep = $line.IndexOf(': ')
        if ($sep -lt 0) {
            Write-Ok 'MCP' $line
            continue
        }
        $head = $line.Substring(0, $sep)
        $rest = $line.Substring($sep + 2)
        if ($rest -like 'none found*') {
            Write-Skip $head $rest
        } else {
            Write-Ok $head $rest
        }
    }
    foreach ($line in ($InstRes.StdErr -split "`r?`n")) {
        if (-not $line) { continue }
        $sep = $line.IndexOf(': ')
        if ($sep -lt 0) {
            Write-Warn 'MCP' $line
        } else {
            $head = $line.Substring(0, $sep)
            $rest = $line.Substring($sep + 2)
            Write-Warn $head "$rest  -> fs mcp install --agent $head"
        }
    }
}

# -- done ----------------------------------------------------------------------
Remove-Item -Force -ErrorAction SilentlyContinue $Log
$Elapsed = [int]((Get-Date) - $StartTime).TotalSeconds
Write-Host ''
Write-Col "  Done in ${Elapsed}s." 'Green'
Write-Host ''
Write-Host '  Next'
if ($RestartShell) {
    Write-Host '              ' -NoNewline
    Write-Col 'open a new terminal if using cmd.exe or another window (this PowerShell window is ready)' 'Yellow'
}
Write-Host '    ' -NoNewline
Write-Col ('{0,-11}' -f 'fs login') 'White' -NoNewline
Write-Host ' save your FAOSTAT username and password in the keychain'
Write-Host '    ' -NoNewline
Write-Col ('{0,-11}' -f 'fs doctor') 'White' -NoNewline
Write-Host ' check credentials, connection and MCP setup'
Write-Host ''
