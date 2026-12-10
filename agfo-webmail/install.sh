#!/bin/bash
# AGFO Webmail: SnappyMail with one-click sign-in, plus autodiscover, for all mail domains of this server.
# Needs the program files from an AGFO Webmail server in WEBMAIL_SRC (tar.gz: public_html + data/{configs,domains,plugins}).
set -euo pipefail
BASE=${BASE:?webmail.ornek.com}; IP=${IP:?sunucu ip}; MAIL=${MAIL:?mail sunucu adi}; SRC=${WEBMAIL_SRC:?tar.gz}; EMAIL=${EMAIL:?eposta}
HERE=$(cd "$(dirname "$0")" && pwd); ZONE=${BASE#*.}; H=/home/$BASE; TS=$(date +%Y%m%d-%H%M%S)
B=/root/agfo-retired/webmail-$TS; mkdir -p "$B" /etc/agfo
cp -p /usr/local/lsws/conf/httpd_config.conf /etc/dovecot/master-users /etc/opendkim/SigningTable /etc/opendkim/KeyTable "$B/"
if ! dig +short "@127.0.0.1" "$BASE" A | grep -qx "$IP"; then
  pdnsutil add-record "$ZONE" "${BASE%%.*}" A 3600 "$IP"
  pdnsutil increase-serial "$ZONE"; pdns_control purge "$ZONE\$"; pdns_control notify "$ZONE"
fi
for i in $(seq 1 20); do dig +short @8.8.8.8 "$BASE" A | grep -qx "$IP" && break; sleep 5; done
if [ ! -f "/usr/local/lsws/conf/vhosts/$BASE/vhost.conf" ]; then
  timeout 280 cyberpanel createWebsite --package Default --owner admin --domainName "$BASE" --email "$EMAIL" --php 8.2 --ssl 1 --dkim 0 --openBasedir 0
fi
for t in SigningTable KeyTable; do
  cmp -s "$B/$t" "/etc/opendkim/$t" || { cat "$B/$t" > "/etc/opendkim/$t"; systemctl reload-or-restart opendkim; }
done
U=$(awk '$1=="extUser"{print $2;exit}' "/usr/local/lsws/conf/vhosts/$BASE/vhost.conf"); [ -n "$U" ] && id "$U" >/dev/null
T=$(mktemp -d); tar xzf "$SRC" -C "$T" --no-same-owner
rm -f "$H/public_html/index.html"
cp -r "$T/public_html/." "$H/public_html/"
D=$H/snappymail-data; mkdir -p "$D/_data_/_default_"; cp -r "$T/data/." "$D/_data_/_default_/"; rm -rf "$T"
sed -i -E 's/^allow_admin_panel *=.*/allow_admin_panel = Off/; s/^admin_password *=.*/admin_password = ""/' "$D/_data_/_default_/configs/application.ini"
install -m 644 "$HERE/agfo-autoconfig.php" "$H/public_html/agfo-autoconfig.php"
# "localhost" does not resolve on every server
sed -i 's/"host": "localhost"/"host": "127.0.0.1"/' "$D/_data_/_default_/domains/default.json"
printf '{"mail_host":"%s"}\n' "$MAIL" > "$H/agfo-autoconfig.json"
if ! grep -q agfo-autoconfig "$H/public_html/.htaccess"; then
  { cat <<'X'
<IfModule mod_rewrite.c>
RewriteEngine On
RewriteCond %{HTTP_HOST} ^(autodiscover|autoconfig)\. [NC]
RewriteCond %{REQUEST_URI} !^/(agfo-autoconfig\.php|\.well-known/acme-challenge/)
RewriteRule ^ /agfo-autoconfig.php [L]
</IfModule>
X
    cat "$H/public_html/.htaccess"; } > "$H/.h"; mv "$H/.h" "$H/public_html/.htaccess"
fi
install -m 640 "$HERE/../agfo-domain-manager/webmail/agfo-sso.php" "$H/agfo-sso.php"
if ! grep -q '^agfo_webmail:' /etc/dovecot/master-users; then
  PW=$(python3 -c 'import secrets;print(secrets.token_urlsafe(36))')
  HASH=$(printf '%s\n%s\n' "$PW" "$PW" | doveadm pw -s SHA512-CRYPT 2>/dev/null | tail -1)
  [[ "$HASH" == \{SHA512-CRYPT\}* ]]
  [ -z "$(tail -c1 /etc/dovecot/master-users)" ] || echo >> /etc/dovecot/master-users
  printf 'agfo_webmail:%s\n' "$HASH" >> /etc/dovecot/master-users
  ( umask 077; PW="$PW" python3 -c "import json,os;json.dump({'master_user':'agfo_webmail','master_password':os.environ['PW']},open('$D/agfo-sso.json','w'))" )
  unset PW HASH
fi
chown -R "$U:$U" "$H/public_html" "$D" "$H/agfo-autoconfig.json"; chown "$U:nogroup" "$H/public_html"; chown "root:$U" "$H/agfo-sso.php"
chmod -R go= "$D"; chmod -R u=rwX,go=rX "$H/public_html"; chmod 750 "$H/public_html"; chmod 644 "$H/agfo-autoconfig.json"
[ "$(doveconf -h auth_master_user_separator)" = "*" ] || { echo 'auth_master_user_separator "*" degil'; exit 1; }
printf '{"url":"https://%s/","sso_script":"%s/agfo-sso.php","user":"%s","php":"/usr/local/lsws/lsphp82/bin/php"}\n' "$BASE" "$H" "$U" > /etc/agfo/webmail.json
printf '{"base":"%s","ip":"%s","mail_host":"%s"}\n' "$BASE" "$IP" "$MAIL" > /etc/agfo/webmail-sync.json
install -m 755 "$HERE/agfo-webmail-sync" /usr/local/sbin/agfo-webmail-sync
cat > /etc/systemd/system/agfo-webmail-sync.service <<X
[Unit]
Description=AGFO Webmail: webmail/autodiscover names for mail domains
After=network-online.target
[Service]
Type=oneshot
Environment=HOME=/root
ExecStart=/usr/local/sbin/agfo-webmail-sync
TimeoutStartSec=900
X
cat > /etc/systemd/system/agfo-webmail-sync.timer <<X
[Unit]
Description=AGFO Webmail names, every 10 minutes
[Timer]
OnBootSec=5min
OnUnitInactiveSec=10min
[Install]
WantedBy=timers.target
X
systemctl daemon-reload
/usr/local/sbin/agfo-webmail-sync
systemctl enable -q --now agfo-webmail-sync.timer
echo "KURULDU (yedek: $B)"
