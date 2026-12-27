# AGFO Webmail

- `https://webmail.<domain>` opens webmail, `autodiscover.<domain>` (Outlook) and `autoconfig.<domain>` (Thunderbird) hand out the
  server settings, for every domain that has a mailbox on the server and whose public MX is the server.
- `mail.<domain>`: every such domain also gets its own IMAP/SMTP name with a valid certificate (Dovecot `local_name`, Postfix SNI). The server's own mail name and existing CyberPanel settings stay.
- `agfo-webmail-sync` (timer, 10 min) adds missing DNS records, web listener names and one shared certificate; existing records are left alone.
- One-click sign-in from Domain Center: `agfo-domain-manager/webmail/`.
- Install: `BASE=webmail.x IP=… MAIL=x EMAIL=… WEBMAIL_SRC=/root/webmail-src.tgz bash install.sh`
