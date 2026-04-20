# Rebuild dbtool-opengauss-deploy.zip (run from repo root).
$ErrorActionPreference = "Stop"
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $here
$zip = Join-Path $here "dbtool-opengauss-deploy.zip"
$files = @(
    "README.md",
    "dbtool.py",
    "requirements.txt",
    "dbtool.json",
    "fc_dbtool.json",
    "ts_cfg.dmp",
    "fc20250721.dmp",
    "install.sh",
    "install.ps1",
    "run-dbtool.cmd",
    "run-dbtool.sh",
    "package.ps1",
    ".gitignore",
    "git-sync.ps1"
)
foreach ($f in $files) {
    if (-not (Test-Path (Join-Path $here $f))) {
        Write-Error "Missing file: $f"
    }
}
Compress-Archive -LiteralPath $files -DestinationPath $zip -Force
Get-Item $zip | Format-List FullName, Length, LastWriteTime
