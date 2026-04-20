#!/usr/bin/env sh
# Run dbtool from this directory (same folder as dbtool.py).
DIR=$(CDPATH= cd -- "$(dirname "$0")" && pwd)
cd "$DIR" || exit 1
if command -v python3 >/dev/null 2>&1; then
  exec python3 "$DIR/dbtool.py" "$@"
fi
exec python "$DIR/dbtool.py" "$@"
