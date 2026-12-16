#!/bin/bash
# Domain Center SSH Terminal'e agspain (Ispanya) ekler: Domain Center 1.7.0'i uygular,
# agspain'i kaydeder ve agspain'de calistirilacak anahtar satirini yazar.
set -uo pipefail
export HOME=/root
say() { echo "[agspain-ssh] $*"; }
die() { echo "[agspain-ssh] HATA: $*" >&2; exit 1; }
[ "$(id -u)" = 0 ] || die "root gerekli"
[ -x /usr/local/sbin/agfo-dc-ssh ] || die "agfo-dc-ssh yok: once agfo-dns 1.4.2 paketini kurun"
grep -q '1.4.2' /opt/agfo-dns/VERSION 2>/dev/null || say "UYARI: agfo-dns surumu $(cat /opt/agfo-dns/VERSION 2>/dev/null) (1.4.2 bekleniyordu)"

say "Domain Center guncelleniyor"
HERE="$(cd "$(dirname "$0")" && pwd)"
DCU="$(command -v agfo-dc-update 2>/dev/null || true)"
[ -n "$DCU" ] || DCU="$HERE/agfo-dc-update"
"$DCU" apply || die "Domain Center guncellenemedi ($DCU)"

say "agspain kaydediliyor"
/usr/local/sbin/agfo-dc-ssh add agspain agspain --label "İspanya" </dev/null
RC=$?
/usr/local/sbin/agfo-dc-ssh list
if [ "$RC" = 0 ]; then
  say "tamam: Domain Center -> SSH Terminal -> İspanya"
else
  echo
  echo "============================================================"
  echo " Dugme eklendi. Baglanti icin agspain'de (root) su satiri bir kez calistirin:"
  echo
  echo "  mkdir -p ~/.ssh && echo '$(/usr/local/sbin/agfo-dc-ssh pubkey)' >> ~/.ssh/authorized_keys && chmod 600 ~/.ssh/authorized_keys"
  echo "============================================================"
fi
exit 0
