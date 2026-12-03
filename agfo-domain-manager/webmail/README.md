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
- `application.ini` `[security] secfetch_allow = "mode=navigate,dest=document,site=cross-site;mode=navigate,dest=document,site=same-site"`:
  the Webmail button opens SnappyMail from Domain Center (another site); without this SnappyMail answers
  "Disallowed Sec-Fetch … Site: cross-site". Framing stays blocked (`X-Frame-Options: DENY`).
- Domain Center asks for the link from the open page (fetch, same session) and only the webmail URL is
  opened in the new tab; a form POST into a new tab lost the session (Invalid CSRF token) and a 303 to
  another origin was blocked by the panel CSP (`form-action 'self'`).
