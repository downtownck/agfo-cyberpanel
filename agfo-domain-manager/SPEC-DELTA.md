# 0.6.2 sürüm notu

0.6.1'in tek merkez mimarisi korunur. Bu düzeltme yalnız mevcut SSH güven kaydının geçişini, anlaşılır bağlantı hatalarını ve panel durmadan yapılan yükseltme ön kontrolünü kapsar. Güncel teslim kapsamı `docs/0.6.2-delivery.md` içindedir; önceki teslim kaydı korunur.

## 0.6.1 sürüm notu

Bağlayıcı kaynak `SPEC.md` v3.0'dır. Tek kurulum Netcup, geçici SSH işçisi Hetzner; mail ve DNS yetkisi ayrı doğrulanır. Güncel teslim kapsamı `docs/0.6.1-delivery.md` içindedir. Aşağıdaki eski sürüm notları tarihsel kayıttır; v3 ile çelişen iki ayrı panel/kurulum veya doğrudan dal yayını uygulanmaz.

---

## 0.6.0 — Mail şablonu iş emri

30 Kasım 2026 tarihli kullanıcı iş emri bu sürümde mail akışını tanımlar. Dal `feat/dm-0.6.0-mail-sablonu`, taban 0.5.4 düzeltmesidir. Kullanıcı bu sürümün GitHub Release olarak doğrudan yayımlanmasını yetkilendirmiştir; main birleştirmesi beklenmez ve main doğrudan değiştirilmez.

Mail ekleme artık uygulanabilir dokuz adımlı bir kuyruktur. Şablon, plan parmak izi, kilitler, kaldığı yerden devam, geri alma ve ayrı anahtar yenileme işlemleri kullanılır. Kurulum mail/DNS profili uygulamaz; mevcut alan adlarının denetimi salt okunur sistem sorguları ve özel kayıt dosyasıyla yapılır. Kullanıcı kararı beklenen agfocert.com ve agfocert.es kapsam dışındadır.

Netcup ve Hetzner kendi yerel mail imzalayıcısını yönetir. DNS yazması yalnızca doğrulanmış yerel birincil bölgede yapılır. Hetzner'daki AGFO ikincil bölgeleri birincile dönüştürülmez; bu alan adlarının DNS kayıtları birincil üzerinde veya dış sağlayıcıda uygulanmak üzere gösterilir. Mevcut Netcup DNS Sync akışı aynen korunur.

SPEC v2.0'ın eski sürüm takvimi ve Netcup relay varsayımı son iş emrinin yerine geçmez: doğrudan gönderim şablonu kullanılır; gönderene bağlı mevcut relay okunur ve uyarı gösterilir. Önceki 0.5.4 işlev envanteri ve canlı kabul sınırları docs/0.6.0-delivery.md içindedir.

## 0.5.4 — Current delta

Manual synchronization has a persistent job identity and authenticated status/history endpoints. The request starts a detached worker and returns its actual queue state. One active manual request is retained; repeated requests reuse it. The worker waits up to 25 minutes for the shared maintenance gate and exclusive DNS lock without interrupting the current operation.

For each eligible zone, a manual run explicitly clears the cache, requests notification, retrieves on Hetzner and verifies SOA plus record content. Each phase records its outcome, including skipped steps after a failure. A failed notification can still use the existing explicit-transfer fallback and remains a warning. External authority and other existing safety checks remain enforced.

The worker atomically writes a new report timestamp before its terminal job record. Errors also create a fresh error report. The panel disables duplicate clicks, displays queue/running/result feedback, polls active jobs across tab changes and reloads, and redraws the report and history when the job finishes. Connection and malformed-response failures are visible and retries are bounded. Periodic synchronization retains its 15-minute schedule and does not force already matching zones.

An engine fingerprint captured before import is rechecked while both locks are held. An intervening upgrade causes an explicit retryable failure before any DNS operation. Removal holds the submission lock and exclusive maintenance gate throughout its existing cleanup; queued/running manual jobs block removal without being interrupted.

## 0.5.3 — Retained primary-zone behavior

New Netcup zones created by the explicit website or fresh restore action are provisioned as primary with the verified Hetzner Tailscale peer as an additive ALSO-NOTIFY and ALLOW-AXFR-FROM target. Preconditions include the running PowerDNS primary setting, exact local/peer identity, no pre-existing zone and no configured external authority. Existing DNS records, existing zone kinds, global PowerDNS configuration and operator repairs are preserved. The existing DNS lock protects new-zone provisioning from reconciliation.

After primary changes, cache purge precedes notification. Notify queue acknowledgement and secondary verification remain distinct. NATIVE zones retain explicit transfer reconciliation without silent conversion. Reviewed no-mail application already purged before notify; its rollback now withholds notify when restored wire answers remain unverified. The 15-minute scheduler is retained as periodic reconciliation in addition to notifications.

## 0.5.2 — Retained timer compatibility

Empty systemd timer arrays may be absent from show output, even with --all. Verification accepts that documented formatter behavior while preserving all nonempty-calendar, scalar identity and interval checks. Runner observes the worker's status for up to five seconds and surfaces failures seen during that window; later outcomes remain in the private status file. No existing DNS records or timing policy are changed by this compatibility fix.

## 0.5.1 — Retained upgrade behavior

Managed upgrades run asynchronously from a checksummed private working copy. The worker waits up to 25 minutes for the maintenance and DNS locks, holds those descriptors throughout the transaction, and reads live configuration and menu only after acquisition. Waiting does not stop the timer or DNS service. Queue/wait/install/menu-verification outcomes remain distinct. Manual DNS sync now respects the maintenance gate. These changes address the reported 0.5.0 seven-and-a-half-second lock timeout; the 0.5.0 feature scope is retained.

## 0.5.0 — Retained feature scope

TXT record comparisons use decoded concatenated bytes per RR. The fixed scheduler interval is 15 minutes. Existing passwords and menu-token settings persist. The dynamic menu token is restricted by the real CyberPanel session ACL and verified on the target before mutation.

No-mail DNS is now executable only for a reviewed, existing, unsigned AGFO primary zone with verified parent delegation. The separate web-only action cannot silently apply mail DNS. Transactions, backups, exact-state rechecks, primary validation and pending-secondary status are required. Installation itself does not apply no-mail records.

The package is a scoped Domain Manager release, not full SPEC v2.0 acceptance. Actual server/SQL/replication tests remain unperformed in the local verification workspace. General shared all-tools menu lifecycle and destructive trace removal are not implemented; existing site/DNS data and private history remain preserved.

The following sections describe earlier release scope and are superseded by the current delta where they differ.

## 0.4.2

Both Hetzner and Netcup carry PROD services; NS2 remains secondary. Separate local zone storage from configured external authority. Show exact record-level comparison and bounded authoritative query evidence without equating sampled equality to full zone equivalence. Retain protected DNS, existing menu, authentication and bulk transfer. Add no-mail plan profile, not execution. Tailscale HTTPS uses the existing certificate and authorization. Menu SSO requires verified administrator-only integration; do not embed a privileged credential in an unverified menu.

## 0.4.1 — Quick Actions dashboard

Eight quick actions and a live, searchable, combined Netcup/Hetzner domain list, with per-domain action menus and DNS filtering. Mail and WordPress are planning-only; DNS action opens synchronization status, not a record editor. Park/forward/default labels are reported only for verified managed files, otherwise the UI shows an unclassified site. URL routing accepts query strings. Existing 0.4.0 upgrades replace only the dashboard code and preserve the menu, DNS worker, authentication, configuration and job data. No separate Hetzner installation.

# SPEC v2.0 delta for first release

User explicitly promoted Bulk Transfer into the first 1.0.0 release. The required acceptance path is: bulk CSV validation; source API/token authorization per site; freeze source writes; verified export; fresh target provisioning; isolated restore; independent database and HTTP/SSL checks; separate on-confirmation DNS cutover; post-cutover checks and explicit source token revocation. Existing site overwrites and destructive source cleanup are forbidden by default. No domain registrar transfer is implied by Bulk Transfer. This milestone implements export and a controlled restore candidate but does not fulfill every first-release acceptance criterion.

Remaining gates from SPEC v2.0: production menu/install/uninstall/manifest/package infrastructure, secure peer operations and locks; live primary/secondary creation and native placeholder handling; safe delete, SSL, inventory and recovery; full first-release live acceptance. No live deployment or GitHub publication performed.

0.3.0: DNS Sync is a Domain Manager component, not a separate product. Netcup PROD/NS1 is authoritative for managed zones; Hetzner PROD/NS2 remains production-critical. Worker independent of UI. Bulk Transfer stays first-release scope. No destructive DNS changes. Local verification only; no live acceptance yet.

0.3.1: Correct SQL TSV parsing; no scope or DNS policy changes.

0.3.2: Netcup-only installation; transient verified SSH secondary execution, no separate Hetzner package or remote daemon.

0.3.3: Asynchronous install; read-only RRset comparison diagnostics, no relaxation of sync acceptance.
