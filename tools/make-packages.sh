#!/usr/bin/env bash
# Her aracı, Package Runner'a doğrudan yüklenebilecek bir ZIP'e paketler.
# Çıktı: dist/<arac>-<surum>.zip  (install.sh arşivin kökünde olur)
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DIST="${ROOT}/dist"
rm -rf "$DIST"; mkdir -p "$DIST"

for dir in "${ROOT}"/agfo-*/; do
  name="$(basename "$dir")"
  [ -f "${dir}install.sh" ] || continue
  version="$(cat "${dir}VERSION" 2>/dev/null || echo "0.0.0")"
  version="${version//[$'\t\r\n ']}"
  out="${DIST}/${name}-${version}.zip"
  if [ "$name" = agfo-domain-manager ] && [ -f "${dir}release.json" ]; then
    archive="${ROOT}/packages/${name}/${name}-${version}.zip"
    python3 - "$dir" "${ROOT}/packages" <<'PYARCHIVE'
import sys
from pathlib import Path
sys.path.insert(0,sys.argv[1])
import package_archive
print(package_archive.retain(Path(sys.argv[1]),Path(sys.argv[2]))['sha256'])
PYARCHIVE
    cp "$archive" "$out"
    printf '%s (verified version archive)\n' "$(basename "$out")"
    continue
  fi
  ( cd "$dir" && zip -rq "$out" . -x '*__pycache__*' '*.pyc' 'config/config.json' \
      'config/providers.json' 'config/proposals.json' 'config/audit.log' 'config/tls/*' 'config/keys/*' )
  printf '%s  (%s)\n' "$(basename "$out")" "$(du -h "$out" | cut -f1)"
done
echo "Paketler: ${DIST}"
