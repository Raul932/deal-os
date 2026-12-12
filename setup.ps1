<#
.SYNOPSIS
  One-time setup for a Deal OS laptop (Windows). Safe to run again.

.DESCRIPTION
  Installs the tools the project needs (git, gh, uv, Node, pnpm, FFmpeg) with winget,
  installs Python 3.11 through uv, then installs backend and frontend dependencies
  if those folders exist. Writes .env and CLAUDE.local.md if they are missing.

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File setup.ps1 -Lane backend -Name Raul
#>
param(
    [ValidateSet('backend', 'frontend')]
    [string]$Lane,
    [string]$Name
)

$ErrorActionPreference = 'Stop'
Set-Location -Path $PSScriptRoot

function Update-SessionPath {
    $machine = [Environment]::GetEnvironmentVariable('Path', 'Machine')
    $user = [Environment]::GetEnvironmentVariable('Path', 'User')
    $env:Path = "$machine;$user"
}

function Test-Tool([string]$Command) {
    return [bool](Get-Command $Command -ErrorAction SilentlyContinue)
}

function Install-Tool([string]$Command, [string]$WingetId) {
    if (Test-Tool $Command) {
        Write-Host "ok       $Command"
        return
    }
    Write-Host "install  $Command ($WingetId)"
    winget install --id $WingetId --exact --silent --accept-package-agreements --accept-source-agreements
    Update-SessionPath
    if (-not (Test-Tool $Command)) {
        throw "$Command was installed but is not on PATH yet. Close this terminal, open a new one and run setup.ps1 again."
    }
}

function Invoke-Step([string]$Label, [scriptblock]$Action) {
    Write-Host "run      $Label"
    & $Action
    if ($LASTEXITCODE -ne 0) {
        throw "$Label failed (exit code $LASTEXITCODE)."
    }
}

if (-not (Test-Tool 'winget')) {
    throw 'winget is missing. Install "App Installer" from the Microsoft Store, then run setup.ps1 again.'
}

Write-Host '--- Tools ---'
Install-Tool 'git' 'Git.Git'
Install-Tool 'gh' 'GitHub.cli'
Install-Tool 'uv' 'astral-sh.uv'
Install-Tool 'node' 'OpenJS.NodeJS.LTS'
Install-Tool 'ffmpeg' 'Gyan.FFmpeg'

if (-not (Test-Tool 'pnpm')) {
    Invoke-Step 'npm install -g pnpm@11' { npm install -g pnpm@11 }
    Update-SessionPath
    if (-not (Test-Tool 'pnpm')) {
        throw 'pnpm was installed but is not on PATH yet. Close this terminal, open a new one and run setup.ps1 again.'
    }
}
else {
    Write-Host 'ok       pnpm'
}

$nodeMajor = [int]((node --version).TrimStart('v').Split('.')[0])
$pinnedMajor = [int]((Get-Content '.nvmrc' -TotalCount 1).Trim())
if ($nodeMajor -lt 22) {
    throw "Node $nodeMajor is too old. Install Node $pinnedMajor (nvm install $pinnedMajor; nvm use $pinnedMajor) and run setup.ps1 again."
}
if ($nodeMajor -ne $pinnedMajor) {
    Write-Warning "Node $nodeMajor found, .nvmrc pins $pinnedMajor. Both laptops should run the same major: nvm install $pinnedMajor; nvm use $pinnedMajor"
}

Write-Host '--- Python ---'
# Python comes from uv. A bare "python" on Windows can be the Microsoft Store stub: always use "uv run".
Invoke-Step 'uv python install 3.11' { uv python install 3.11 }

Write-Host '--- Dependencies ---'
if (Test-Path 'backend\pyproject.toml') {
    Invoke-Step 'uv sync (backend)' { uv sync --directory backend }
}
else {
    Write-Host 'skip     backend/ is not in this checkout yet'
}
if (Test-Path 'package.json') {
    Invoke-Step 'pnpm install (root)' { pnpm install }
}
else {
    Write-Host 'skip     root package.json is not in this checkout yet'
}
if (Test-Path 'frontend\package.json') {
    Invoke-Step 'pnpm install (frontend)' { pnpm --dir frontend install }
}
else {
    Write-Host 'skip     frontend/ is not in this checkout yet'
}

Write-Host '--- Git ---'
# The pre-push hook blocks direct pushes to main (GitHub Free cannot protect a private branch).
Invoke-Step 'git config core.hooksPath .githooks' { git config core.hooksPath .githooks }

Write-Host '--- Local files ---'
if ((Test-Path '.env.example') -and (-not (Test-Path '.env'))) {
    Copy-Item '.env.example' '.env'
    Write-Host 'created  .env from .env.example: fill in the keys'
}

if ($Lane -and (-not (Test-Path 'CLAUDE.local.md'))) {
    if ($Lane -eq 'backend') {
        $dev = 'Dev 1'; $owned = 'backend/'; $other = 'frontend/'; $prefix = 'be/'
    }
    else {
        $dev = 'Dev 2'; $owned = 'frontend/'; $other = 'backend/'; $prefix = 'fe/'
    }
    $who = if ($Name) { $Name } else { $env:USERNAME }
    $lines = @(
        '# This checkout',
        '',
        "- Developer: $who ($dev)",
        "- Lane: $Lane. You own ``$owned``.",
        "- Do not edit ``$other`` or the shared files without the developer telling the other developer first.",
        "- Branch prefix: ``$prefix``",
        "- Pick tasks with: ``gh issue list --assignee ""@me"" --state open``"
    )
    [IO.File]::WriteAllLines((Join-Path $PSScriptRoot 'CLAUDE.local.md'), $lines)
    Write-Host "created  CLAUDE.local.md ($dev, $Lane)"
}
elseif (-not (Test-Path 'CLAUDE.local.md')) {
    Write-Warning 'CLAUDE.local.md is missing. Run: setup.ps1 -Lane backend|frontend -Name <you>'
}

gh auth status *> $null
if ($LASTEXITCODE -ne 0) {
    Write-Warning 'GitHub CLI is not logged in. Run: gh auth login'
}

Write-Host ''
Write-Host 'Setup finished. Next: pnpm dev   (backend http://localhost:8000/health, frontend http://localhost:3000)'
