# AGFO Webmail (SnappyMail)

Hetzner: https://webmail.agfo.app (SnappyMail 3.2.1, site user webma4718, PHP 8.2).

- `agfo-sso-plugin.php` → `snappymail-data/_data_/_default_/plugins/agfo-sso/index.php`
  A login whose password is the server-side master password signs in as `<address>*agfo_webmail`
  (Dovecot master user); the account keeps showing the real address.
- `agfo-sso.php` → `/home/webmail.agfo.app/agfo-sso.php` (CLI, run as the site user): prints a one-time
  SSO hash valid ~10 s. Domain Manager calls it through `POST /mail/accounts` `op=webmail`
  (`mailboxes.webmail_link`), configured by `/etc/agfo/webmail.json` (url, sso_script, user, php).
- `agfo-theme.css` → `public_html/themes/AGFO/styles.css`, default theme `AGFO@custom`.
- Master credential: `/etc/dovecot/master-users` line `agfo_webmail:` (SHA512-CRYPT) and
  `snappymail-data/agfo-sso.json` (site user, 0600, outside the web root). CyberPanel upgrades may
  rewrite master-users with only its own user; re-add the line if Webmail buttons stop signing in.
- Mail data lives outside the web root (`/home/webmail.agfo.app/snappymail-data`, set in include.php).
