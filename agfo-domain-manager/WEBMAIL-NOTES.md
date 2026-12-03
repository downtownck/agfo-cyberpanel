# Webmail operating notes (after 0.8.2)

Kept outside README.md, which is part of the signed 0.8.2 release manifest.

- `application.ini` `[security] secfetch_allow = "mode=navigate,dest=document,site=cross-site;mode=navigate,dest=document,site=same-site"`:
  the Webmail button opens SnappyMail from Domain Center (another site); without this SnappyMail answers
  "Disallowed Sec-Fetch … Site: cross-site". Framing stays blocked (`X-Frame-Options: DENY`).
- Domain Center asks for the link from the open page (fetch, same session) and only the webmail URL is
  opened in the new tab; a form POST into a new tab lost the session (Invalid CSRF token) and a 303 to
  another origin was blocked by the panel CSP (`form-action 'self'`).
