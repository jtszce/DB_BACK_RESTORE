# Cross-compile for Linux (requires Go on PATH). Run from repo root:
#   .\build-linux.ps1

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
$env:CGO_ENABLED = "0"

Write-Host "==> linux/amd64"
$env:GOOS = "linux"
$env:GOARCH = "amd64"
go build -trimpath -ldflags="-s -w" -o dbtool-linux-amd64 .

Write-Host "==> linux/arm64 (aarch64)"
$env:GOOS = "linux"
$env:GOARCH = "arm64"
go build -trimpath -ldflags="-s -w" -o dbtool-linux-arm64 .

Write-Host "==> linux/arm GOARM=7 (32-bit ARMv7)"
$env:GOOS = "linux"
$env:GOARCH = "arm"
$env:GOARM = "7"
go build -trimpath -ldflags="-s -w" -o dbtool-linux-armv7 .
Remove-Item Env:\GOARM -ErrorAction SilentlyContinue

Write-Host "Done:"
Get-Item .\dbtool-linux-amd64, .\dbtool-linux-arm64, .\dbtool-linux-armv7 | Format-Table Name, Length
