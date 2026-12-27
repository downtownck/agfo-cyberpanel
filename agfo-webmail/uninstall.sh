#!/bin/bash
# Removes AGFO Webmail. The CyberPanel site (webmail.…) is deleted from the panel afterwards.
set -e
systemctl disable -q --now agfo-webmail-sync.timer 2>/dev/null || true
rm -f /etc/systemd/system/agfo-webmail-sync.{service,timer} /usr/local/sbin/agfo-webmail-sync /etc/agfo/webmail.json /etc/agfo/webmail-sync.json /etc/agfo/httpd_config.conf.webmail-bak /var/lib/agfo/webmail-sync.json
sed -i '/^agfo_webmail:/d' /etc/dovecot/master-users
sed -i -e '/^# AGFO Webmail$/d' -e '\#^!include_try /etc/dovecot/agfo-names.conf$#d' /etc/dovecot/dovecot.conf
M=$(postconf -hn tls_server_sni_maps | sed -E 's#hash:/etc/postfix/agfo_sni,? ?##'); postconf -e "tls_server_sni_maps=$M"
rm -f /etc/dovecot/agfo-names.conf /etc/postfix/agfo_sni /etc/postfix/agfo_sni.db /etc/agfo/dovecot.conf.webmail-bak
systemctl reload dovecot; postfix reload
systemctl daemon-reload
