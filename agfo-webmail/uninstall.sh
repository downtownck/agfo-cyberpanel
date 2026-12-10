#!/bin/bash
# Removes AGFO Webmail. The CyberPanel site (webmail.…) is deleted from the panel afterwards.
set -e
systemctl disable -q --now agfo-webmail-sync.timer 2>/dev/null || true
rm -f /etc/systemd/system/agfo-webmail-sync.{service,timer} /usr/local/sbin/agfo-webmail-sync /etc/agfo/webmail.json /etc/agfo/webmail-sync.json /etc/agfo/httpd_config.conf.webmail-bak /var/lib/agfo/webmail-sync.json
sed -i '/^agfo_webmail:/d' /etc/dovecot/master-users
systemctl daemon-reload
