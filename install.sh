#!/usr/bin/env sh
# Install Python deps for dbtool (openGauss backup). Python 3.7+ required.
set -e
SCRIPT_DIR=$(CDPATH= cd -- "$(dirname "$0")" && pwd)
cd "$SCRIPT_DIR"

if command -v python3 >/dev/null 2>&1; then
  PY=python3
elif command -v python >/dev/null 2>&1; then
  PY=python
else
  echo "ERROR: python3 or python not found in PATH." >&2
  exit 1
fi

echo "Using: $($PY --version)"
$PY -m pip install -r requirements.txt

echo ""
echo "Install done."
echo "  Run:  $SCRIPT_DIR/run-dbtool.sh export -h"
echo "  Or:   cd \"$SCRIPT_DIR\" && $PY dbtool.py export -h"
