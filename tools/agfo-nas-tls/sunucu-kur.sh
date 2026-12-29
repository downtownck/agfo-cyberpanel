#!/bin/bash
# Usage: AD=<name> NAS=<nas tailscale ip> ADRES=<this server's tailscale ip> bash sunucu-kur.sh   (run next to the other files)
set -e
: "$AD" "$NAS" "$ADRES"; [ -n "$AD" ] && [ -n "$NAS" ] && [ -n "$ADRES" ]
K=/etc/agfo/nas-tls; S=/opt/agfo-nas-tls; A=/root/.acme.sh
install -d -m 700 $K; install -d -m 755 $S
install -m 755 sertifika-ver.py $S/; install -m 700 dns_agfopdns.sh $A/dnsapi/
cat > $S/yenile.sh <<E
#!/bin/bash
umask 077; cat $K/ana.key $K/zincir.pem > $K/tek.pem.y && mv $K/tek.pem.y $K/tek.pem && systemctl restart agfo-nas-tls
E
chmod 700 $S/yenile.sh
cat > /etc/systemd/system/agfo-nas-tls.service <<E
[Unit]
Description=AGFO NAS certificate hand-over (Tailscale only)
After=network-online.target tailscaled.service
[Service]
Environment=IZINLI=$NAS ADRES=$ADRES PORT=18850
LoadCredential=tek.pem:$K/tek.pem
ExecStart=/usr/bin/python3 -I $S/sertifika-ver.py
DynamicUser=yes
ProtectSystem=strict
ProtectHome=yes
PrivateTmp=yes
NoNewPrivileges=yes
Restart=always
RestartSec=10
[Install]
WantedBy=multi-user.target
E
systemctl daemon-reload; systemctl enable -q agfo-nas-tls
$A/acme.sh --issue --server letsencrypt --dns dns_agfopdns --dnssleep 25 -k ec-256 -d "$AD" || [ $? = 2 ]
$A/acme.sh --install-cert --ecc -d "$AD" --key-file $K/ana.key --fullchain-file $K/zincir.pem --reloadcmd "$S/yenile.sh"
systemctl is-active agfo-nas-tls
