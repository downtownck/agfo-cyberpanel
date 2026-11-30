# AGFO Domain Manager 0.6.0

Tam `agfo-domain-manager-0.6.0.zip` paketini önce **Netcup**, sonra **Hetzner** üzerindeki **CyberPanel → AGFO Package Runner** ile kurun; kökteki `install.sh` çalışır. Aynı ZIP iki sunucuyu da destekler. 0.5.4 düzeltmeleri tabandadır; yönetilen 0.4.x/0.5.x kurulumları ayarlar korunarak arka planda yükseltilir. Sunucu kimliği `/var/lib/agfo/server.json` dosyasından okunur. Netcup DNS birincili, Hetzner DNS ikincili olarak kalır.

## Mail şablonu

**Mail** ekranında yalnızca **Alan adı**, **İlk hesap** ve **Profil** bulunur. Profil **Kendi sunucusu** veya **Mail yok** olabilir. Toplu girişte her satır `alan_adı,hesap` biçimindedir. **Planla** mevcut durumu ve kayıtları gösterir; **Uygula** onaylanan planı kalıcı kuyruğa ekler. Hesap şifresi güvenli biçimde üretilir ve yetkili oturumda bir kez gösterilir. Mevcut hesabın şifresi değiştirilmez.

| Sıra | Adım | Doğrulama |
|---|---|---|
| 1 | Ön kontrol | CyberPanel alan adı, DNS yetkisi, plan parmak izi, relay ve PTR |
| 2 | DKIM anahtarı | 2048 bit, yeni seçici `s<yıl>`; aynı yıl sonraki anahtar `s<yıl>b` |
| 3 | İmzalayıcı tabloları | Alan adına ait satırlar, zamanlı yedek, OpenDKIM restart |
| 4 | DNS kayıtları | SPF dışındaki TXT korunur; MX/DMARC/DKIM; SOA artır → purge → notify |
| 5 | Mail hesabı | CyberPanel JSON `errorMessage` ve oluşan hesabın tekrar okunması |
| 6 | Yeniden imza kontrolü | Hesap açılışı sonrası değişen seçici geri düzeltilir |
| 7 | Yayılım | ns1/ns2 ve Google/Cloudflare; DKIM anahtarının tamamı ve SOA |
| 8 | Yerel imza | Yerel hesaba ileti, Message-ID ile doveadm, gerçek ileti üzerinde opendkim-testmsg |
| 9 | Sonuç kartı | SPF / DKIM / DMARC / MX / PTR / ns2; her biri için neden |

Yeni mail işlemi site oluşturmaz. CyberPanel alan adı veya alt alan adı kaydı yeterlidir. Alt alan adının kayıtları mevcut yetkili üst bölgede tutulabilir. Harici DNS ve yerel ikincil bölge için hiçbir DNS yazması yapılmaz; açık anahtar oluşunca tam, kopyalanabilir kayıt listesi gösterilir. Kayıtlar dış sağlayıcıda yayımlandıktan sonra doğrulama yeniden çalıştırılabilir. PTR uyuşmazlığı kurulumu durdurmaz; sonuç kartı bunu uyarı olarak korur.

Şablonlar `/opt/agfo-domain-manager/templates/mail/self-hosted.json` ve `none.json` dosyalarındadır. Genel IPv4, Postfix adı ve bildirim hedefleri kurulumda okunur; sunucuya özel değerler ZIP ve public depoya yazılmaz. `*.source.json` dosyaları değişkenleri içeren kaynak şablonlardır. **Mail ayarları** alanı sunucu IPv4, mail adı, DNS modu, ns1/ns2 ve Tailscale bildirim hedeflerini düzenler. Ayar değişikliği bekleyen eski planı geçersiz kılar.

Mevcut 15 dakikalık zamanlayıcı Netcup üzerinde DNS + mail denetimi, Hetzner üzerinde mail denetimi yapar. Denetim test maili göndermez. KeyTable seçicisi, dosyadan türetilen açık anahtar ve DNS uyuşmazsa kart kırmızı olur. **Şablonu yeniden uygula** mevcut anahtarı kullanır; **Anahtarı yenile** yeni seçici kullanır. Eski DNS anahtarı en az yedi gün ve yeni anahtar sağlıklı doğrulanana kadar korunur. Harici DNS için süresi dolan eski kaydın kaldırılması elle yapılacak işlem olarak gösterilir.

`panlectic.info` ve `agfocert.net` mevcut imzalayıcıları okunarak denetime alınır; çalışan `default` seçicisi kendiliğinden değiştirilmez. `agfo.dev` ve `cemalkara.com` için Hetzner'ın gerçek imzalayıcı yapısı önce incelenir. Desteklenmeyen bir yapı otomatik dönüştürülmez. `agfocert.com` ve `agfocert.es` kullanıcı kararı bekler: şablon uygulanmaz ve denetim kayıtlarına dokunulmaz. Bu karar bekleme durumu genel ayar ekranından topluca kaldırılamaz.

Kuyrukta her alan adı ve dokuz adım ayrı kaydedilir. **Devam et**, **Geri al**, **Terk et** işlemleri mevcut kayda bağlıdır. Geri alma yalnızca hâlâ bu işin yazdığı değeri taşıyan DNS ve imzalayıcı satırlarını geri getirir; sonradan yapılan başka düzenlemeler korunur. Mail kutuları, iletiler ve kurtarma için gereken özel anahtarlar otomatik silinmez.

Kurulumun yerel kontrolleri Gmail kabulünün yerine geçmez. Canlı kabulte iki sunucuda test alanı, ikinci hesap, apex doğrulama TXT'si, ns2 ve Gmail'in gerçek SPF/DKIM/DMARC başlıkları ayrıca kontrol edilir. Bu kaynak paketinin doğrulama kanıtı ve sınırları [0.6.0 teslim notunda](docs/0.6.0-delivery.md) listelenir.

## Korunan bileşenler

| Component | Behavior |
|---|---|
| Manual DNS synchronization | A durable job records queue, progress and final outcome. The button disables immediately, then refreshes the report, timestamp and history automatically; errors remain visible. |
| New Netcup DNS zones | Website creation and fresh Site Pull restore verify primary mode and the Hetzner peer, then provision only their new zone as primary with additive Tailscale notification/AXFR targets. Existing zones and external authorities are preserved. |
| DNS notifications | Clear this zone's cache before queueing a notification. NS2 transfer and authoritative verification remain separate; the 15-minute worker still reconciles missed or equal-serial changes. |
| Upgrade waiting | A verified private copy survives Runner cleanup. A systemd worker waits up to 25 minutes for the maintenance and DNS locks, then validates the current installation and upgrades automatically. The existing DNS operation is never stopped or killed. |
| TXT comparison | Decode each TXT record's quoted strings and DNS escapes, join its strings without inserting spaces, and compare the resulting bytes. Do not join separate TXT records. Real content, TTL and duplicate-count differences remain detectable. |
| Menu login | A persistent token creates the usual IP-bound session and redirects immediately to `/`. The password remains valid and unchanged. A CyberPanel Django tag checks the logged-in account's real administrator ACL before generating the link; no token is stored in a shared template. |
| DNS scheduler | Both initial and repeating intervals are **15 minutes**. The updater checks the schedule loaded by systemd, including conflicting drop-ins. An empty `TimersCalendar` array may be omitted from `systemctl show --all`; this is accepted. Real calendar entries remain blocked. An intentionally stopped timer remains stopped. |
| Mail yok | Actual MX/SPF/DMARC changes are available through an authenticated, reviewed DNS action. Web changes and mail DNS changes have separate buttons and approvals. |

## Install and upgrade

Upload `agfo-domain-manager-0.6.0.zip` to Package Runner on each target and run its root `install.sh`. Python 3.8+ and the existing CyberPanel, `dig` and systemd are required. Netcup reconciliation additionally requires PowerDNS, the MySQL client, Tailscale and the verified SSH peer. An external-DNS Hetzner mail installation does not require a local DNS database. Mail application checks the existing Postfix, Dovecot, OpenDKIM tools and signer configuration; it does not install or replace the mail stack.

Version 0.5.3 applies the reported primary-notification corrections to future zone creation and DNS publication. Installation does not rewrite `pdns.conf`, restart PowerDNS, or convert existing zones. The running primary setting must already be enabled for new Netcup zone creation. The operator-reported repairs to existing zones are preserved.

Version 0.5.2 fixes the false `DNS timer has an unexpected calendar schedule` failure. The special timer-array printer in systemd v255 emits no `TimersCalendar` line for an empty array, even with `--all`. The previous verifier incorrectly required that line. Scalar identity and timing properties, the exact two 15-minute monotonic entries, and rejection of actual calendar entries remain enforced. A real conflicting calendar entry is now included in the bounded failure message for diagnosis.

Version 0.5.0 incorrectly stopped the timer and allowed only 7.5 seconds for an existing DNS operation to release its lock. A normal reconciliation can last longer. Version 0.5.1 queues managed upgrades using `systemd-run`, from a checksum-verified copy under the private state directory. It returns promptly to Runner and does not depend on the temporary extraction directory. Repeated submissions of the same active version reuse the existing job.

The worker holds the maintenance and DNS lock descriptors throughout the transaction. It waits for those locks before reading the current configuration, installed manifest or menu. The timer and running DNS service remain untouched while waiting. Once the locks are acquired, it validates the installed role/version, service definitions, live menu markup, CyberPanel WSGI file access and administrator ACL rendering. It then pauses the timer, backs up replaced files, installs the complete payload, and checks local HTTPS and the effective 15-minute schedule. Existing rollback and timer-state restoration apply. A lock timeout makes no installation or service change.

Runner observes progress for up to five seconds after launching the worker. An observed failure is printed with its recorded reason and returns a nonzero exit; ongoing work prints its actual phase and `NOT installed yet`. Later failures remain in `/var/lib/agfo/domain-manager/upgrade-status.json`: `waiting-web` or `waiting-dns` is a wait, `failed` requires reading its message, and `installed-menu-pending` means the code and panel checks completed while the separate menu reload remains to be checked. The worker still has its separate 25-minute lock deadline. Do not start a new operation during a 0.4.x upgrade; those old processes predate the maintenance gate. Version 0.5.0 web jobs share the lock; version 0.5.1 also gates manual DNS sync.

Passwords, existing tokens, disabled-token preferences, allow-IP policy, certificates, DNS configuration, site files and transfer state are retained. The installer does not apply a no-mail profile. It never prints the password or menu token. A private initial-password recovery file, if already present, remains at `/var/lib/agfo/domain-manager/panel-initial-password`.

The own menu link is updated using its observed element structure. If missing, only a unique, parsed Package Runner leaf can be used as an anchor. Unknown or ambiguous markup causes a clear failure before a guessed edit. The small Django tag and optional new `templatetags/__init__.py` are tracked as owned additions. Root CyberPanel workers read the existing private configuration. For a verified non-root management worker, a separate mode-0600 file contains only the menu token and public panel address, owned by that worker's exact UID. Its executable and ancestry under the active `lscpd` service are checked before access is granted. The original configuration and private state keep their permissions; unrelated website workers are not granted access.

CyberPanel's restart is queued for 20 seconds after the background installation finishes. Its separate verifier records success or restores only this release's unchanged menu/tag files on failure. Installation output saying “queued” does not mean either the upgrade or this deferred step has finished. Check:

```bash
cat /var/lib/agfo/domain-manager/upgrade-status.json
cat /opt/agfo-domain-manager/VERSION
cat /var/lib/agfo/domain-manager/menu-status.json
python3 /opt/agfo-domain-manager/dns_timer.py verify
systemctl list-timers agfo-domain-manager-dns.timer --no-pager
```

The installed version must be `0.6.0` and `menu-status.json` must report `verified`. Refresh CyberPanel, then click **AGFO Domain Manager**. A plain manually typed panel URL still uses password login unless that browser already has a valid session. The menu token is separate from the password. Set `auth.token_login` to `false` in the private panel configuration to retain password-only login; the installer preserves that choice.

The reviewed ZIP is reproduced under `/var/lib/agfo/packages/agfo-domain-manager/` and indexed with its SHA-256. A different archive for an existing version is refused. Release bytes are deterministic across Python/zlib versions.

## Manual DNS synchronization

On Netcup, choose **Şimdi senkronize et** in **DNS Sync**. The button immediately changes to **Çalışıyor…**. A worker waiting for an upgrade or existing DNS operation reports **Kuyrukta, sırada 1 iş**. Repeated requests reuse the same active job. The shared maintenance gate and exclusive DNS lock keep this worker compatible with upgrades, no-mail writes and the periodic reconciler; a 25-minute wait timeout records a failure without stopping another operation.

For each eligible zone the manual worker performs cache purge, notification, explicit retrieval on Hetzner and SOA/content comparison, even if the previous report showed matching records. **İş geçmişi** records each phase as completed, failed or skipped. A failed notification can still fall back to the verified explicit transfer and is reported as a warning. Excluded external zones are not modified. The periodic worker retains its 15-minute schedule and skips unnecessary transfers for matching zones.

A successful or failed job writes a new report timestamp before its terminal state. The panel polls the active job across tab changes and reloads, then redraws the table and displays a result such as **3 bölge eşleşik**. A lost connection, malformed response or worker that stops without a result produces visible feedback. After bounded connection retries, **Durumu yenile** resumes status retrieval without starting a second operation.

Authenticated `POST /dns/sync` returns the job; `GET /dns/status` includes the current job and report; `GET /jobs` adds `dns_jobs` while preserving existing web/transfer fields. Private history is stored under `/var/lib/agfo/domain-manager/dns-jobs/`. Systemd uses a transient unit for each job and sends diagnostics to its journal. No new Python dependency is required.

If an upgrade replaces the DNS engine while a job waits, the job records a clear failure before any DNS action and asks for a new request with the installed version. It does not combine an older loaded primary engine with newly installed secondary code.

## Apply Mail yok

1. Open **Park Et**, **Yönlendir**, or **Varsayılan sayfa**, select the domain(s), and choose **Mail yok**. Mixed CSV plans support `mail_profile=no-mail`.
2. Select **Planla**. If needed, **Web işlemlerini uygula** creates/updates the website. It explicitly does not apply the mail DNS part. Native CyberPanel site creation can create its local DNS zone.
3. Select **DNS farkını göster**. The panel reads the live zone and shows each current MX/SPF/DMARC policy beside the proposed value.
4. Select **Mail yok kayıtlarını uygula** and confirm the displayed domain list. Reviews expire after 15 minutes, belong to the current browser session, and cannot be reused. Any intervening DNS edit requires a fresh review.

The desired records are:

| Owner | Type | Priority | Content |
|---|---|---|---|
| domain | MX | 0 | `.` |
| domain | TXT | — | `v=spf1 -all` |
| `_dmarc.domain` | TXT | — | `v=DMARC1; p=reject; sp=reject; adkim=s; aspf=s` |

This declares a domain that accepts no mail and authorizes no senders; receiving systems enforce the published SPF/DMARC policy. Existing mail DNS policies are replaced only after that specific diff is approved. Unrelated verification TXT, DKIM, web records, disabled records and mailbox data remain intact. Existing RRset TTLs are retained; conflicting TXT TTLs require review.

Execution requires an existing unsigned local primary zone with publicly delegated `ns1.agfocert.net` and `ns2.agfocert.net`. The parent referral and absence of DS are checked. External zones such as the configured Directnic `agfocert.com` zone, protected infrastructure names, secondary zones, aliases/delegation conflicts and unsupported database layouts are blocked before writing. A new undelegated domain must first complete its zone/delegation setup; this release does not migrate registrars or external DNS.

The writer backs up the zone privately, rechecks the reviewed state inside a single InnoDB transaction, changes only the reviewed policies, advances SOA, purges the zone cache and checks the primary's authoritative answers. It requests the existing per-zone secondary transfer without expanding AXFR ACLs, then checks NS2. Failed primary verification triggers a guarded rollback only if no unrelated change intervened. A lost commit/rollback response is reported as uncertain and is never automatically replayed.

Results distinguish `applied-and-verified`, `applied-pending-replication`, `stale-plan`, `rolled-back`, `rollback-blocked`, and `apply-outcome-unknown`. Pending replication is shown as a warning, not complete verification. Backups and outcomes are kept in `/var/lib/agfo/domain-manager/mail-dns-backups/`.

## Other retained functions

The eight Quick Actions, real two-server inventory, domain search/filter, per-domain menu, single/bulk/CSV planning, managed static/park/forward websites, separate SSL issuance, DNS status/trigger, Site Pull bulk export and verified fresh Netcup restore remain available. WordPress clean installation and destructive deletion remain planning-only. Mailbox provisioning uses the separate reviewed mail-template workflow. “Mail yok” is a DNS policy operation, separate from mailbox provisioning.

The DNS worker still uses the verified existing SSH connection and Tailscale for primary-to-secondary transfer. TXT normalization does not rewrite the stored record representation. DNS status distinguishes storage warnings, authoritative content/SOA mismatches and operational errors. External authority labels and local storage labels remain separate; the Directnic label is a configured mapping, not a new public lookup result.

The HTTPS service can also bind a verified local Tailscale IPv4 address, sharing authentication and job locks. The existing certificate must cover the browser hostname. No firewall/Tailscale ACL expansion is made by the upgrade.

Local CLI and loopback planning/transfer UI instructions are retained in [the 0.4.2 reference](docs/README-0.4.2.md); historical release-status statements there describe that version. Production entry is the authenticated HTTPS panel, not the loopback planning UI.

## New zones and DNS notifications

The new-zone setup runs only inside an explicit fresh Netcup website or Site Pull restore action. It holds the existing DNS lock while checking that no zone exists, verifying the Netcup and Hetzner identities, creating the CyberPanel website and configuring the newly created zone. Existing managed websites keep their current DNS settings. A configured external authority stays excluded, and a Hetzner hosting placeholder is not promoted to primary.

The helper reads the running daemon's primary setting without displaying configuration values. It requires an unsigned zone with the AGFO apex NS pair. It saves the prior zone kind and relevant metadata privately, preserves every existing notification/transfer target, and appends only the verified Hetzner Tailscale address. A newly created NATIVE zone is promoted to primary after cache clearing. No NS/A/MX/TXT record or registrar delegation is rewritten by this setup.

Publication clears the zone cache, checks the primary's authoritative SOA and then queues NOTIFY. A temporary publication failure retains the configured primary zone and reports pending notification/replication. A settings validation failure retains the created website, current zone settings and private before-state backup for review; it does not overwrite metadata that an external administrator may have changed. The notification result never claims NS2 has synchronized. Periodic DNS Sync still verifies data and performs explicit transfer reconciliation where needed, including legacy NATIVE zones and equal-serial record changes.

The no-mail executor keeps its existing commit, purge, authoritative record verification and notify order. Its restored records are no longer announced when rollback wire verification fails. Neither this package installation nor a read-only plan sends a test email or applies a DNS profile.

## Verification scope

See `TEST-RESULTS.txt` for the actual release test run. Tests include local HTTPS token login, CSRF and session-bound DNS reviews, TXT single/split representation, genuine mismatch detection, transaction/rollback outcome handling, menu structure and ACL isolation, effective timer parsing and package integrity.

The local verification workspace has no production CyberPanel, systemd PID 1, MySQL/PowerDNS server or server session. SQL/system commands are simulated in unit tests; real database writes, production menu rendering and live DNS replication have not been executed here. The release suite and byte-compilation checks run on Python 3.8.20; exact results are recorded separately. On-server installer checks are required and must not be described as already passed.

The project is still below 1.0: full external DNS adapters, general RRset editing, registrar transfer, destructive domain deletion and shared all-tools menu lifecycle are outside this release. This package owns only its own registry/tag/menu entry. A CyberPanel update that replaces templates may require rerunning this installer.

## Removal

Removal holds the DNS submission and maintenance locks until cleanup finishes. A queued/running manual DNS job, active upgrade or web operation blocks removal before menu or service changes. The existing menu-removal rollback behavior and retained DNS/private history remain unchanged.

```bash
bash /opt/agfo-domain-manager/uninstall.sh
```

Removal is scoped to installed Domain Manager services, its owned menu/tag/registry and owned firewall entry. Other tools and site/DNS data are retained. Existing configuration, audit backups, transfer state and package archives are intentionally preserved; this is a documented exception to the repository's eventual complete trace-removal target.

## Technical references

- [PowerDNS TXT storage and wire splitting](https://doc.powerdns.com/authoritative/appendices/types.html#txt)
- [DKIM TXT string concatenation, RFC 6376 §3.6.2.2](https://www.rfc-editor.org/rfc/rfc6376.html#section-3.6.2.2)
- [SPF TXT string concatenation, RFC 7208 §3.3](https://www.rfc-editor.org/rfc/rfc7208.html#section-3.3)
- [Null MX, RFC 7505](https://www.rfc-editor.org/rfc/rfc7505.html)
- [PowerDNS primary and native modes](https://doc.powerdns.com/authoritative/modes-of-operation.html)
- [PowerDNS per-zone notification and AXFR metadata](https://doc.powerdns.com/authoritative/domainmetadata.html)
- [PowerDNS cache purge and notify commands](https://doc.powerdns.com/authoritative/manpages/pdns_control.1.html)
- [PowerDNS Generic MySQL backend](https://doc.powerdns.com/authoritative/backends/generic-mysql.html)
- [systemd timer semantics](https://www.freedesktop.org/software/systemd/man/latest/systemd.timer.html)
- [systemd v255 timer-array printer](https://github.com/systemd/systemd/blob/v255/src/systemctl/systemctl-show.c)
