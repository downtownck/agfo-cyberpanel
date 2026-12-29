#!/bin/sh
# Usage: AD=<name> NAS=<nas tailscale ip> KAYNAK=<http://server:18850> sh nas-kur.sh
K=/volume1/AGFO/nas-agent/tls; N=agfo-nas-tls; T=agfo-tailscale
[ -n "$AD" ] && [ -n "$NAS" ] && [ -n "$KAYNAK" ] || { echo "DURDU: ayar eksik"; exit 1; }
docker inspect $T >/dev/null 2>&1 || { echo "DURDU: $T yok"; exit 1; }
if ! docker inspect $N >/dev/null 2>&1; then
 for p in 48D4 46A1; do grep -qi ":$p 00000000:0000 0A" /proc/net/tcp && { echo "DURDU: port dolu ($p)"; exit 1; }; done
fi
mkdir -p $K && chmod 700 $K || exit 1
cat > $K/Caddyfile <<E
{
	admin unix//tmp/caddy.sock
	auto_https off
	persist_config off
	servers {
		protocols h1 h2
	}
}
http://:18081 {
	bind 127.0.0.1
	redir https://$AD{uri} 302
}
https://:18644 {
	bind 127.0.0.1
	tls /veri/tek.pem /veri/tek.pem
	redir / /desktop/?os=ugospro 302
	reverse_proxy $NAS:9999 {
		header_down Location "^http://[^/]+:9999/" "https://$AD/"
	}
}
E
cat > $K/baslat.sh <<'E'
#!/bin/sh
al(){ wget -q -T 10 -O /veri/tek.yeni "$KAYNAK/tek.pem" && grep -q 'PRIVATE KEY' /veri/tek.yeni && grep -q 'END CERTIFICATE' /veri/tek.yeni || { rm -f /veri/tek.yeni; return 1; }
 cmp -s /veri/tek.yeni /veri/tek.pem && { rm -f /veri/tek.yeni; return 1; }; mv /veri/tek.yeni /veri/tek.pem; }
umask 077; al; until [ -s /veri/tek.pem ]; do sleep 10; al; done
caddy run --config /veri/Caddyfile --adapter caddyfile & P=$!
trap 'kill $P; wait $P; exit 0' TERM INT
i=0; while kill -0 $P 2>/dev/null; do sleep 30 & wait $!; i=$((i+1)); [ $((i%720)) = 0 ] && al && caddy reload --force --config /veri/Caddyfile --adapter caddyfile --address unix//tmp/caddy.sock; done
exit 1
E
docker pull -q caddy:2-alpine || { echo "DURDU: indirilemedi"; exit 1; }
docker rm -f $N >/dev/null 2>&1
docker run -d --name $N --network host --restart unless-stopped -e KAYNAK="$KAYNAK" -v $K:/veri --entrypoint /bin/sh caddy:2-alpine /veri/baslat.sh || exit 1
i=0; until wget -q --no-check-certificate -O /dev/null https://127.0.0.1:18644/desktop/ 2>/dev/null || curl -fsk -o /dev/null https://127.0.0.1:18644/desktop/ 2>/dev/null; do i=$((i+1)); [ $i -gt 20 ] && { docker logs --tail 15 $N; echo "OLMADI: eski adres calisiyor"; exit 1; }; sleep 2; done
docker exec $T tailscale serve --bg --tcp 443 tcp://127.0.0.1:18644 && docker exec $T tailscale serve --bg --tcp 80 tcp://127.0.0.1:18081 && docker exec $T tailscale serve status && echo TAMAM
