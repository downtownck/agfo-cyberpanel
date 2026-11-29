# AGFO Domain Manager 0.4.2 — Netcup installation

Upgrade the existing managed 0.4.0/0.4.1 installation by uploading this full ZIP to Netcup Package Runner. No separate Hetzner package. Both hosts carry live production workloads; NS1/NS2 roles are independent of that label. Existing authentication, menu, DNS data, firewall configuration and transfer state are retained. The upgrade pauses the DNS timer without killing an active transfer, snapshots replaced code, verifies local HTTPS and rolls code back on panel-health failure. If an active DNS or web job prevents a safe upgrade, rerun after that job finishes. An intentionally stopped timer remains stopped.

## Changes

- DNS Sync records stored RRset differences by owner, type, TTL, priority, record content (TXT and unfamiliar record types use SHA-256 fingerprints), and duplicate count. Empty internal record types are omitted; disabled records were already excluded. It also queries up to 20 differing RRsets per zone directly against NS1 over Tailscale and NS2's public address, distinguishes matching content from matching TTLs, and reports unchecked queries. This is not a full DNS delegation or zone audit. Unresolved storage differences stay visible as warnings, while confirmed authoritative content/SOA differences and operational failures remain errors. Unchanged transfer mismatches have a 15-minute retry cooldown; normal checks continue. No automatic correction of TTL, disabled records, serial or local database rows.
- Both hosts display PROD. The reported Directnic authority for agfocert.com is a configured override, not a new DNS query result. The old local NATIVE zone is still shown separately and excluded from automatic reconciliation. Further external providers may be configured with the optional `external_dns` map in the private worker configuration.
- Park, forwarding and static-page plans include a Mail profile selector: preserve (default) or no-mail (Null MX, SPF -all, DMARC reject). CSV supports `mail_profile`. No-mail is explicitly PLAN ONLY; execution refuses that profile until actual authority and active mail have been checked and a separate DNS approval path exists. No MX/SPF/DMARC changes or mail deletion on upgrade.
- HTTPS panel binds the existing address plus the verified local Tailscale IPv4 address if available, sharing the same authentication, login rate limits and job locks. The authenticated dashboard reports its Tailscale URL. Existing TLS certificate and access policy are retained; the certificate must match the hostname used by the browser. Firewall/Tailscale ACLs are not widened.
- Existing Quick Actions, live inventory, single/bulk web plans, supported web executor, Site Pull export and fresh-site restore are retained. Menu entry and password login are preserved; a persistent root-capable login token is not embedded in an unverified CyberPanel menu.

## Verification and limitations

Local tests and package structure are checked before delivery; live DNS, actual CyberPanel menu/authentication and production operations require on-server acceptance. The code does not imply that every public record matches. WordPress clean install, actual mail provisioning, manual RRset editing and safe destructive operations remain unimplemented.

---

## Historical notes (earlier releases; superseded where indicated above)

## 0.4.1 — Quick Actions dashboard

Eight quick actions and a live, searchable, combined Netcup/Hetzner domain list, with per-domain action menus and DNS filtering. Mail and WordPress are planning-only; DNS action opens synchronization status, not a record editor. Park/forward/default labels are reported only for verified managed files, otherwise the UI shows an unclassified site. URL routing accepts query strings. Existing 0.4.0 upgrades replace only the dashboard code and preserve the menu, DNS worker, authentication, configuration and job data. No separate Hetzner installation.

# AGFO Domain Manager 0.3.3 - DNS worker pilot

Install target: Netcup CyberPanel. Managed secondary: Hetzner CyberPanel over existing SSH. This is a Package Runner-installable headless DNS worker pilot with the existing development CLI and local planner. Not the full SPEC v2.0 production web release. No live server operation or GitHub publication has been performed.

## Implemented

- Previous 0.1.0 planner, inventory and static web executor retained.
- Per-domain bulk CSV (mixed park/forward/site/default profiles; validation and plan export).
- Site Pull 1.0.1 batch export via actual REST endpoints, with private SQLite job state, source TLS validation, no redirects, per-pack/SQL hash validation, ZIP member safety and count checks, retry and reuse of verified complete bundles.
- Controlled restore CLI for fresh target sites: CyberPanel createWebsite/createDatabase, existing trusted WP-CLI and installed source PHP, unprivileged file extraction and WP-CLI, database scoped account, binary-mode mysql, imported table verification, fresh wp-config salts, removal of copied Site Pull token records. No automatic DNS switch; no existing site overwrite. Restore has not been run against a real CyberPanel installation. Native site creation can create placeholder DNS records. Failures retain resources for inspection; restore is NOT automatically resumed or rolled back. Do not use on production without a test-domain validation.
- Read-only dual-authority DNS comparison and BIND preview for a new intentionally mail-disabled park domain. DNS writes are now implemented separately by dns_sync.py.

## Development UI

Python standard library only; Python 3.8 syntax supported. Start as a regular user, not root:

```bash
python3 -m unittest -v
python3 transfer_ui.py
```

Open http://127.0.0.1:18825/ on the same computer, or use an SSH tunnel to that loopback port. Never publish it or reverse-proxy it to the Internet. This local-only UI has Host/Origin checks, not production panel authentication. It can export source site data; it cannot execute root restore or DNS changes. Exported data can contain personal data and credential hashes; store privately. A local non-root export folder cannot be handed to the root restore CLI directly; the supported target workflow is the root export CLI below. Do not bypass folder ownership checks. CSV examples in `examples/`.

## Bulk domain plans

```bash
python3 bulk.py examples/bulk-domains.csv --output /tmp/domain-plan.json
```

`web_executor.py` takes JSON plans with only one target server per invocation and an explicit approval. It creates or changes only fresh/previously tracked static web sites, refusing unknown existing files or zones. It does NOT implement alias, independent component deletion, mail, SSL or cross-host DNS writes. Native site creation can create a local placeholder zone. Do not apply on production until live test validation; run the preflight first. No zone/website is changed by the planner.

## Site Pull bulk transfer - test domain first

1. Install Site Pull 1.0.1 at each source. Generate a separate temporary token. Freeze writes or take a maintenance window: the plugin uses offset-based SQL and file packs, not a transactionally consistent snapshot. WordPress multisite, subdirectory WordPress, domain rename, mailboxes, root files outside wp-content, custom WP core modifications are not supported by this exporter. Standard WordPress core is downloaded/verified during restore. Cache and backups excluded by Site Pull are not transferred.
2. Put a CSV at `/root/dm-transfer.csv` on the intended target host, owned by root and mode 0600. Columns: `domain,server,source,token`. `source` is the canonical HTTPS root address of the same domain, no redirects. Keep tokens out of terminal history, GitHub and chat. Do not commit this CSV. Actual target import commands are given here for testing only, not validated production instructions.
3. Run plan and export on the corresponding target host:

```bash
umask 077
python3 transfer.py --work /root/dm-transfers plan /root/dm-transfer.csv --server netcup
python3 transfer.py --work /root/dm-transfers export /root/dm-transfer.csv --server netcup --confirm EXPORT
python3 transfer.py --work /root/dm-transfers status
```

For Hetzner use `--server hetzner`. This is a real read-only pull; each completed export is reused only after verifying integrity. Failed exports can be retried from the beginning with a valid token. A retained complete bundle is never silently overwritten. The source plugin cleanup endpoint is global, so it is not called automatically.

4. After the live capability scan and an isolated restore test, a fresh target restore can be tested using `python3 restore.py --work /root/dm-transfers --server netcup --server-ip <actual-local-public-IP> --domains <verified-export-domain> --confirm RESTORE-NEW-SITES-ALLOW-LOCAL-DNS`. The command requires root, installed matching PHP, trusted root-owned PHP WP-CLI PHAR and MySQL, and rejects existing target sites/zones. An incomplete restore is retained for manual review; never delete it or rerun blindly. User must verify HTTP/HTTPS, plugin compatibility and source data integrity before separately approving DNS. Revoke the original source token and remove the credential CSV when no longer needed.

## DNS (read only)

`python3 dns_cluster.py park-zone <domain> --target <host-ip> --confirm NO-MAIL-PREVIEW` prints a proposed BIND zone with Null MX/SPF -all/DMARC reject. It is NOT safe to use for an existing mail domain. `python3 dns_cluster.py verify <domain> --primary <ip> --secondary <ip> --target <ip>` compares direct authoritative responses. It does not verify full zone contents, registration delegation, DNSSEC or recursive propagation. No DNS write is performed.

## Release blockers

- Production authenticated HTTPS service, shared menu/manifest/package lifecycle, mandatory common/ and packages/index.json work; these are missing in the current GitHub repo and have not been modified.
- Verified CyberPanel/PowerDNS native capabilities on both hosts, automatic Netcup primary/Hetzner secondary provisioning including native placeholder reconciliation, narrow authenticated peer API, cross-server job locking and rollback.
- Safe disable/delete matrix with all affected backups, alias/subdomain, SSL workflow, live acceptance. Mail and WordPress clean-install modules remain later-version scope; bulk Site Pull migration is promoted into first-release scope as requested. Restore itself is code-level only, not live verified.
- GitHub main commit, tag and Release are intentionally withheld. This milestone is not 1.0.0.

Read-only `preflight.sh <actual-local-public-IP>` identifies capabilities. No secrets printed; no changes. Python tests, JS syntax, shell syntax were locally checked. Python 3.8 syntax compatibility was checked with AST, not a Python 3.8 runtime. Test fixtures are synthetic.

## DNS Sync pilot (0.3.3)

Install the ZIP only on Netcup. The secondary worker is sent via stdin over existing verified SSH for each operation; no package, config, daemon, or new port on Hetzner is required. The remote worker checks the live NS2 identity and existing database access; only a transient runtime lock is used for writes. Installer detects local role by matching current authoritative NS A records to local interface addresses. Uses existing root SSH key on Netcup, strict known-host checking and Tailscale for AXFR. No additional network port, no SSH key generation, no changes to SSH configuration. The installer queues the worker without a synchronous DNS scan. The worker checks the SSH key and verified peer before every reconciliation; failure leaves DNS unchanged and is reported in the journal. The source primary is always Netcup; only local NATIVE/MASTER/PRIMARY zones with exactly both AGFO apex NS records and without DNSSEC are eligible. External/independent/signed zones excluded; TSIG-protected zones require review. Existing NS2 NATIVE/primary or foreign-primary zones are blocked. Missing secondary is created only after complete AXFR preflight. Existing records are transferred through PowerDNS, never replaced by SQL. SQL is read-only. The only Netcup write is appending the exact peer Tailscale IP to per-zone ALLOW-AXFR-FROM, preserving other entries and logging previous values (auto_acl=true). No blanket AXFR permissions. DNS changes already made by the user are copied, not invented. No zone deletion, type conversion, SOA rewriting, mail or web cutover. Same-serial differences trigger forced retrieval and require matching record hashes; DNSSEC, cross-version record normalization or SOA-EDIT may need manual review. Status verifies secondary stored records, tailnet SOA and public NS2 SOA; it does not prove every publicly served RRset or delegation. Pending/blocked zones are retried by the timer. Status includes per-RRset counts, TTLs and difference classes (no record contents); exit 2 remains a genuine degraded verification result, not an installation failure.

```bash
python3 /opt/agfo-domain-manager/dns_sync.py plan
python3 /opt/agfo-domain-manager/dns_sync.py status
systemctl status agfo-domain-manager-dns.timer --no-pager
journalctl -u agfo-domain-manager-dns.service -n 50 --no-pager
```

Stop automatic writes: `systemctl disable --now agfo-domain-manager-dns.timer; systemctl stop agfo-domain-manager-dns.service` on Netcup. The uninstall script removes installed code and worker units, retains DNS zones and audit state by design. No production authenticated panel, CyberPanel menu integration, signed release or GitHub publication in this pilot. Existing bulk planning/export/restore CLI remains unchanged apart from version; target restore still needs WP-CLI and isolated live acceptance.

## 0.4.0 — Production web panel (Netcup only)

Upload this complete ZIP to Netcup Package Runner. It keeps the previous DNS configuration and state. No package or service is required on Hetzner; the existing verified SSH key is used for remote inventory and supported web operations. The installer verifies TCP 8825 is free, selects an existing TLS certificate, installs the authenticated HTTPS service and prints the URL and initial password. A guarded menu insertion uses the actual Package Runner leaf entry and compiles the resulting template with CyberPanel Django before writing. If the anchor cannot be verified, it leaves the menu untouched; the printed direct URL remains available. No lscpd restart occurs inside the installer request; a delayed reload is scheduled. No changes to PowerDNS worker logic in this release.

Available: two-server inventory, single/multi domain and mixed CSV plans, explicit application of park/static/forward on new or managed sites, separate SSL issuance, existing DNS sync status and trigger, Site Pull bulk export and verified fresh Netcup restore. Restore requires WP-CLI and installed source PHP. Public DNS cutover, DNS RRset editing, native WordPress installation (other than restore), mail provisioning, deletion and Hetzner restore are not executable in this panel. Existing plan and CLI tools are retained. No arbitrary shell endpoint. Password protected with PBKDF2, rate limit, TLS, secure session cookies, CSRF and origin checks. Optional `AGFO_DM_ALLOW_IPS` comma-separated CIDRs; optional `AGFO_DM_PASSWORD` minimum 16 characters. If the certificate has no matching DNS name pointing at NS1, direct IP URL can show a certificate warning; use a trusted hostname with a matching certificate. Firewall port 8825 is opened only with active firewalld; other firewall policies may need a separate allowance.

Uninstall preserves DNS records and private job/configuration state intentionally. Live menu/SSL/firewall and real site actions require on-server verification; local HTTPS tests use a generated test certificate and mocked hosting operations. GitHub release not performed.
