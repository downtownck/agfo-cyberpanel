#!/bin/sh
K=/volume1/AGFO/nas-agent; N=agfo-tailscale; I=tailscale/tailscale:stable
D=$K/tailscale-state; Y=$D-yedek-$(date +%Y%m%d-%H%M%S)
exec >$K/ts-guncelle.log 2>&1
dur(){ echo "DURDU: $1 (hicbir sey degismedi)"; exit 1; }
[ -s $D/tailscaled.state ] || dur "kimlik dosyasi klasorde degil"
docker inspect $N-eski >/dev/null 2>&1 && dur "$N-eski zaten var"
E=$(docker inspect -f '{{range .Config.Entrypoint}}{{printf "%q " .}}{{end}}' $N) || dur "kap okunamadi"
C=$(docker inspect -f '{{range .Config.Cmd}}{{printf "%q " .}}{{end}}' $N) || dur "kap okunamadi"
case "$E$C" in *'$'*|*'`'*) dur "komut elle bakilmali";; esac
case "$C" in *--state=/var/lib/tailscale/tailscaled.state*) ;; *) dur "kap kimligi baska yerde tutuyor";; esac
docker pull -q $I || dur "yeni surum indirilemedi"
eval "set -- $E"; F=$1; [ $# -gt 0 ] && shift
R=; for a in "$@"; do R="$R \"$a\""; done
docker stop $N
if cp -a $D $Y && docker rename $N $N-eski && docker update --restart=no $N-eski &&
 eval "docker run -d --name $N --network host --restart unless-stopped --cap-add NET_ADMIN --device /dev/net/tun:/dev/net/tun -v $D:/var/lib/tailscale ${F:+--entrypoint \"$F\"} $I $R $C"; then
 i=0; while [ $i -lt 30 ]; do
  if docker exec $N tailscale status --json 2>/dev/null | grep -q '"BackendState": *"Running"'; then docker exec $N tailscale version | head -1; echo TAMAM; exit 0; fi
  i=$((i+1)); sleep 2; done
fi
echo "GERI ALINIYOR"
if docker inspect $N-eski >/dev/null 2>&1; then docker logs --tail 15 $N; docker rm -f $N; mv $D $D-hatali-$(date +%s); cp -a $Y $D; docker rename $N-eski $N; fi
docker update --restart=unless-stopped $N; docker start $N; echo "ESKI SURUM CALISIYOR"
