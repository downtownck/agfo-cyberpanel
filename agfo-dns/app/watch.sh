#!/bin/bash
# Restart the panel when it stops answering (any HTTP reply counts as alive).
PORT="$(python3 -c "import json;print(json.load(open('/opt/agfo-dns/config/config.json')).get('port',8827))" 2>/dev/null || echo 8827)"
systemctl is-active --quiet agfo-dns || exit 0
for i in 1 2 3; do
  curl -sko /dev/null -m 8 "https://127.0.0.1:$PORT/healthz" && exit 0
  sleep 4
done
echo "agfo-dns yanit vermiyor, yeniden baslatiliyor"
systemctl restart agfo-dns
