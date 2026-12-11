#!/bin/bash
# CyberPanel sertifikasi yenilenince MeshCentral web sertifikasini esitler.
set -euo pipefail
CFG=/opt/agfo-remote/config/config.json
DATA=/opt/agfo-remote/mc/meshcentral-data
CERT="$(python3 -c "import json;print(json.load(open('$CFG'))['tls']['cert'])")"
KEY="$(python3 -c "import json;print(json.load(open('$CFG'))['tls']['key'])")"
[ -f "$CERT" ] && [ -f "$KEY" ] || { echo "sertifika yok: $CERT"; exit 1; }
if cmp -s "$CERT" "$DATA/webserver-cert-public.crt" && cmp -s "$KEY" "$DATA/webserver-cert-private.key"; then exit 0; fi
install -m 0644 -o agfo-remote -g agfo-remote "$CERT" "$DATA/webserver-cert-public.crt"
install -m 0600 -o agfo-remote -g agfo-remote "$KEY" "$DATA/webserver-cert-private.key"
systemctl restart agfo-remote agfo-remote-gate agfo-remote-hub   # hub dogrudan portta ayni sertifikayi kullanir
echo "sertifika guncellendi, servis yeniden baslatildi"
