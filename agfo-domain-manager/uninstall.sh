#!/bin/bash
set -euo pipefail
exec 2>&1
[ "$(id -u)" = 0 ] || exit 1
SRC=$(cd -- "$(dirname -- "$0")" && pwd)
exec python3 "$SRC/uninstall_guard.py" "$@"
