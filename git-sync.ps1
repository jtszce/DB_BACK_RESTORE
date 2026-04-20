# First-time Git sync helper (requires Git for Windows in PATH).
# Usage: .\git-sync.ps1 [-RemoteUrl https://github.com/you/repo.git]
param(
    [string]$RemoteUrl = ""
)
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

if (-not (Get-Command git -ErrorAction SilentlyContinue)) {
    Write-Error "Git not found. Install: https://git-scm.com/download/win then reopen terminal."
}

if (-not (Test-Path .git)) {
    git init -b main
}

git add -A
$st = git status --porcelain
if (-not $st) {
    Write-Host "Nothing to commit."
    exit 0
}

git commit -m "Add openGauss dbtool backup/restore pack (Python 3.7+)"
if ($RemoteUrl) {
    git remote remove origin 2>$null
    git remote add origin $RemoteUrl
    git push -u origin main
    Write-Host "Pushed to origin."
} else {
    Write-Host "Committed. To push, create a repo on GitHub/GitLab then:"
    Write-Host "  git remote add origin <URL>"
    Write-Host "  git push -u origin main"
}
