# Install Python deps for dbtool (openGauss backup). Python 3.7+ required.
$ErrorActionPreference = "Stop"
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $here

$py = $null
foreach ($c in @("python", "python3")) {
    try {
        $ver = & $c --version 2>&1
        if ($LASTEXITCODE -eq 0 -or $ver) { $py = $c; break }
    } catch { }
}
if (-not $py) {
    Write-Error "python not found in PATH."
}

Write-Host "Using: $( & $py --version )"
& $py -m pip install -r requirements.txt
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

Write-Host ""
Write-Host "Install done."
Write-Host "  Run:  $here\run-dbtool.cmd export -h"
Write-Host "  Or:   cd `"$here`" ; $py dbtool.py export -h"
