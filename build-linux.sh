#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

export CGO_ENABLED=0

echo "==> linux/amd64"
GOOS=linux GOARCH=amd64 go build -trimpath -ldflags="-s -w" -o dbtool-linux-amd64 .

echo "==> linux/arm64 (aarch64)"
GOOS=linux GOARCH=arm64 go build -trimpath -ldflags="-s -w" -o dbtool-linux-arm64 .

echo "==> linux/arm GOARM=7 (32-bit ARMv7, e.g. older Raspberry Pi)"
GOOS=linux GOARCH=arm GOARM=7 go build -trimpath -ldflags="-s -w" -o dbtool-linux-armv7 .

echo "Done:"
ls -la dbtool-linux-amd64 dbtool-linux-arm64 dbtool-linux-armv7 2>/dev/null || ls -la dbtool-linux-*
