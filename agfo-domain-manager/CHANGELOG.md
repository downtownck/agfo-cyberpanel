## 0.5.3 — 2026-11-30

- Provision only zones newly created by Netcup website creation or Site Pull restore as PowerDNS primary zones, with the verified Hetzner Tailscale peer in additive notification and AXFR metadata. Preserve existing zones, external authority exclusions and Hetzner hosting behavior.
- Check the running primary setting and peer identity before website creation. Preserve the operator's existing PowerDNS configuration; do not restart PowerDNS or mass-convert NATIVE zones during installation.
- Clear the zone cache before primary notifications; keep explicit AXFR reconciliation and independent secondary verification. A notification queue acknowledgement never means that NS2 has been verified.
- Retain the no-mail commit → purge → primary verification → notify sequence. Withhold rollback notifications if restored authoritative answers have not been verified.
- Keep the 0.5.2 timer compatibility fix, durable upgrade queue, menu login, TXT normalization, 15-minute reconciliation and complete prior feature inventory.

## 0.5.2 — 2026-11-30

- Fix false calendar-schedule rejection: systemctl's timer-array printer omits an empty TimersCalendar array even with --all. Accept absence or explicitly empty output while retaining real calendar, clock-change, wrong interval and identity checks.
- Exercise the complete upgrade against omitted-calendar output; verify that an actual calendar trigger still causes a guarded rollback.
- Observe background progress for up to five seconds in Runner, surface an observed failure directly, and print the actual ongoing phase with a status command. Record safely attributable early worker validation failures.

## 0.5.1 — 2026-11-30

- Fix the reported upgrade failure when a normal DNS reconciliation holds `dns.lock` for more than 7.5 seconds. Queue managed upgrades from a complete, verified private copy outside Runner's temporary directory.
- Wait up to 25 minutes for the maintenance and DNS locks without stopping DNS or changing the timer. Hold both descriptors through the transaction; perform live preflight only after acquiring them.
- Record queued, waiting, failed and installed/menu-pending outcomes. Prevent duplicate active submissions and preserve staged files if the service launch acknowledgement is uncertain.
- Gate manual DNS sync with the same maintenance lock as web jobs. Keep all 0.5.0 features and upgrade rollback behavior.

## 0.5.0 — 2026-11-30

- Normalize each TXT RR's quoted chunks and DNS escapes to its actual bytes. Preserve separate records, significant spaces/case, real RDATA/TTL differences and copy counts.
- Complete persistent menu-token authentication with clean URL redirect, existing login limits, secure IP-bound cookies, and an administrator-only live-ACL Django template tag. Preserve password, token and disabled-token preference; never put the credential in the shared template or installer logs.
- Replace the 60-second DNS timer with a verified effective 15-minute schedule on both install and upgrade; preserve an intentionally stopped timer.
- Make the no-mail DNS profile executable after actual old/new policy review and explicit session-bound approval. Add private backup, stale-plan guard, scoped InnoDB transaction, SOA increment, primary verification, guarded rollback and explicit pending-secondary result.
- Upgrade the complete payload, menu integration and schedule together with rollback; retain exact versioned ZIPs. Keep all previous Quick Actions, inventory, web, SSL and transfer functions.
- Live server acceptance is not claimed by the local test results.

## 0.4.2 — DNS verification and access

- Display exact differing RRsets, TTLs, RDATA/fingerprints and copy counts; limited authoritative queries show content/TTL equality. Warning-only storage mismatch no longer sets the worker failed; confirmed authoritative content or SOA mismatch remains an error. Cool down repeated unchanged transfers.
- Both hosts labeled PROD; explicitly separate Directnic authority and local NATIVE zone.
- Add no-mail profile for plans and CSV, preserving live mail by default.
- Add local verified Tailscale listener with shared auth/job state and guarded upgrade.
- Preserve existing menu, password, DNS, transfers and Quick Actions. No permanent menu token or automatic mail record modification.

## 0.4.1 — Quick Actions dashboard

Eight quick actions and a live, searchable, combined Netcup/Hetzner domain list, with per-domain action menus and DNS filtering. Mail and WordPress are planning-only; DNS action opens synchronization status, not a record editor. Park/forward/default labels are reported only for verified managed files, otherwise the UI shows an unclassified site. URL routing accepts query strings. Existing 0.4.0 upgrades replace only the dashboard code and preserve the menu, DNS worker, authentication, configuration and job data. No separate Hetzner installation.

## 0.4.0

- Authenticated HTTPS panel on Netcup, live two-server inventory, job execution, DNS status and manual trigger, Site Pull export and new-site Netcup restore.
- Safe menu insertion, no separate Hetzner installation. Existing DNS and CLI code retained.

## 0.3.3 - Asynchronous installation and DNS difference reporting

- Remove synchronous multi-zone peer scan from installer; queue systemd worker without waiting.
- Report excluded-zone reason, record counts, RRset differences and served SOA for pending verification.
- Preserve strict verification, DNS write policy and bulk transfer.

## 0.3.2 - Netcup-only deployment

- Run the secondary worker over verified SSH stdin, without a preinstalled Hetzner application.
- Check remote NS2 identity, root and DB access; retain safe secondary locking.
- Preserve strict SSH host-key checking, existing keys, DNS eligibility rules and bulk transfer.
- Surface known SSH/peer failure reasons without dumping credentials.

## 0.3.1 - DNS inventory hotfix

- Preserve empty trailing TSV columns from MySQL (NATIVE zones have no master).
- Reject genuinely malformed inventory rows with a controlled error.
- Regression tests cover the real subprocess output path. No DNS policy or Bulk Transfer changes.

## 0.3.0 - DNS worker pilot

- Primary-driven reconciliation, strict SSH peer check, Tailscale AXFR, full stored-record fingerprint, safe NS2 creation and forced refresh, systemd timer, status and tests. Existing bulk transfer retained. No production web release.

# Changelog

## 0.2.0 - development milestone
- Added bulk per-domain CSV validation and mixed-profile planning.
- Added Bulk Transfer using Site Pull 1.0.1 API, private persistent status and verified bundle exports.
- Added controlled fresh-site restore CLI (live acceptance pending).
- Added local Bulk Transfer interface and strict Host/Origin checks.
- Added read-only primary/secondary authoritative comparison and new-park DNS preview.
- Retained 0.1.0 planning and static web functionality.
- No production package, tag, GitHub commit, or server deployment.
