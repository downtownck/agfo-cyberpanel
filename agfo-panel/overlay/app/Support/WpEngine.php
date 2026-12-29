<?php

namespace App\Support;

use GuzzleHttp\Psr7\Utils;
use Illuminate\Support\Carbon;
use Illuminate\Support\Facades\Cache;
use Illuminate\Support\Facades\Http;
use RuntimeException;

/**
 * WP Control Center motoruna yerel baglanti (yalniz 127.0.0.1).
 * Panel sunucuda hicbir islem yapmaz; isi motor yapar.
 */
class WpEngine
{
    public const KEY = 'wpcc_key';

    /** @var array<string, array<string, mixed>> */
    private static array $memo = [];

    public const SERVERS = ['netcup' => 'Netcup', 'hetzner' => 'Hetzner'];

    /** Saat dilimi yazili zaman (yedekler UTC tutulur). */
    public static function when(?string $time): string
    {
        try {
            return $time ? Carbon::parse($time)->setTimezone('Europe/Istanbul')->format('d.m.Y H:i') : '';
        } catch (\Throwable) {
            return (string) $time;
        }
    }

    /** @param int|float|null $bytes */
    public static function size($bytes): string
    {
        return match (true) {
            $bytes === null => '—',
            $bytes >= 1e9 => number_format($bytes / 1e9, 1, ',', '.').' GB',
            default => number_format($bytes / 1e6, 0, ',', '.').' MB',
        };
    }

    /** Motorun saati (sunucu saati) Turkiye saatine cevrilir. */
    public static function local(?string $time, string $zone = 'Europe/Berlin'): string
    {
        try {
            return $time ? Carbon::parse($time, $zone)->setTimezone('Europe/Istanbul')->format('d.m.Y H:i') : '';
        } catch (\Throwable) {
            return (string) $time;
        }
    }

    /** Sitenin sunucusunun saat dilimi: yedek adlari o sunucunun saatini tasir. */
    public static function zone(string $site): string
    {
        try {
            $row = collect(self::siteBackups()['rows'] ?? [])->firstWhere('domain', $site);
        } catch (\Throwable) {
            $row = null;
        }

        return ($row['server'] ?? '') === 'hetzner' ? 'UTC' : 'Europe/Berlin';
    }

    /** Is satirlarinin basindaki saat. @param array<int, string> $log @return array<int, string> */
    public static function localLog(array $log, ?string $day): array
    {
        $day = substr((string) $day, 0, 10) ?: date('Y-m-d');

        return array_map(fn (string $l): string => preg_match('/^(\d\d:\d\d:\d\d)(.*)$/su', $l, $m)
            ? Carbon::parse($day.' '.$m[1], 'Europe/Berlin')->setTimezone('Europe/Istanbul')->format('H:i:s').$m[2] : $l, $log);
    }

    /** @return array<string, mixed> */
    private static function call(string $method, string $path, array $data = []): array
    {
        $key = Settings::getSecret(self::KEY);
        if (! $key) {
            throw new RuntimeException('WP Control Center anahtarı kayıtlı değil.');
        }
        $http = Http::baseUrl((string) config('agfo.wpcc_url'))
            ->withToken($key)
            ->withHeaders(['X-DC' => '1'])
            ->acceptJson()
            ->connectTimeout(5)
            ->timeout(180);
        try {
            $res = match ($method) {
                'GET' => $http->get($path, $data),
                'UPLOAD' => $http->withHeaders(['X-Filename' => rawurlencode($data['name'])])
                    ->withBody(Utils::streamFor($data['file']), 'application/zip')->post($path),
                default => $http->asJson()->post($path, $data),
            };
        } catch (\Throwable $e) {
            throw new RuntimeException('WP Control Center yanıt vermiyor.');
        }
        $json = $res->json();
        if (! $res->successful() || ! is_array($json)) {
            $error = is_array($json) ? (string) ($json['error'] ?? '') : '';
            throw new RuntimeException($error === 'auth' ? 'WP Control Center anahtarı geçersiz.' : ($error ?: 'HTTP '.$res->status()));
        }

        return $json;
    }

    /** @return array<string, mixed> */
    private static function cached(string $name, string $path, int $seconds = 300): array
    {
        // Ayni istekte birden cok kez okunur (menudeki sayi, dugmeler, liste); veritabanina bir kez gidilir.
        // Suresi gecen kayit hemen gosterilir, yenisi yanittan sonra alinir; ekran motoru beklemez.
        return self::$memo[$name] ??= Cache::flexible('wpcc:'.$name, [$seconds, 86400], fn () => self::call('GET', $path));
    }

    public static function forget(string ...$names): void
    {
        foreach ($names as $name) {
            Cache::forget('wpcc:'.$name);
            unset(self::$memo[$name]);
        }
    }

    /** @return array<string, mixed> */
    public static function guard(): array
    {
        return self::cached('guard', '/api/guard', 60);
    }

    /** @return array<string, mixed> */
    public static function guardSet(string $server, string $site, string $op): array
    {
        self::forget('guard');

        return self::call('POST', '/api/guard/set', compact('server', 'site', 'op'));
    }

    /** @return array<string, mixed> */
    public static function health(): array
    {
        return self::call('GET', '/api/health');
    }

    /** @return array<string, mixed> */
    public static function healthRefresh(): array
    {
        return self::call('POST', '/api/health/refresh', ['refresh' => true]);
    }

    /** @return array<string, mixed> */
    public static function recovery(bool $refresh = false): array
    {
        // Motor son bilinen durumu hemen verir, siteleri arkada kontrol eder ("busy").
        if ($refresh) {
            return self::$memo['recovery'] = self::call('GET', '/api/rec/sites', ['refresh' => 1]);
        }

        return self::$memo['recovery'] ??= self::call('GET', '/api/rec/sites');
    }

    /** @return array<string, mixed> */
    public static function recoveryStatus(string $server, string $site): array
    {
        return Cache::remember('wpcc:rec:'.$site, 60, fn () => self::call('GET', '/api/rec/status', ['server' => $server, 'site' => $site, 'probe' => 0]));
    }

    /** @return array<string, mixed> */
    public static function recoveryDo(string $server, string $site, string $op, string $plugin = ''): array
    {
        self::forget('recovery', 'rec:'.$site);

        return self::call('POST', '/api/rec/action', compact('server', 'site', 'op', 'plugin'));
    }

    /** @return array<string, mixed> */
    public static function overview(): array
    {
        return self::cached('overview', '/api/overview', 60);
    }

    /** @return array<string, mixed> */
    public static function backups(string $site, string $slug = '', string $kind = 'plugin'): array
    {
        return self::call('GET', '/api/backups', ['site' => $site, 'slug' => $slug, 'kind' => $kind]);
    }

    /** Bir surumun hangi sitelere gidebilecegi. @return array<string, mixed> */
    public static function plan(string $kind, string $slug, string $version): array
    {
        return self::$memo["plan:$kind:$slug:$version"] ??= self::call('GET', '/api/plan', compact('kind', 'slug', 'version'));
    }

    /** ZIP motora dosyadan akitilir. @return array<string, mixed> */
    public static function upload(string $path, string $name): array
    {
        self::forget('overview');
        $file = fopen($path, 'rb');
        if (! $file) {
            throw new RuntimeException('Dosya okunamadı.');
        }

        return self::call('UPLOAD', '/api/upload', ['file' => $file, 'name' => $name]);
    }

    /** @param array<int, string> $slugs */
    public static function archive(string $kind, array $slugs, bool $on): int
    {
        self::forget('overview');

        return (int) (self::call('POST', '/api/archive', [
            'items' => array_map(fn (string $s): array => ['kind' => $kind, 'slug' => $s], $slugs), 'archived' => $on,
        ])['count'] ?? 0);
    }

    // ---- site yedekleri

    /** @return array<string, mixed> */
    public static function siteBackups(bool $fresh = false): array
    {
        if ($fresh) {
            self::forget('wpb');
        }

        return self::cached('wpb', '/api/wpb/sites', 20);
    }

    /** @return array<int, array<string, mixed>> */
    public static function siteBackupList(string $server, string $domain): array
    {
        return self::$memo["wpb:$server:$domain"] ??= self::call('GET', '/api/wpb/list', compact('server', 'domain'))['backups'] ?? [];
    }

    /** @return array<int, array<string, mixed>> */
    public static function siteBackupJobs(string $server, string $domain, string $id): array
    {
        return self::call('GET', '/api/wpb/job', compact('server', 'domain', 'id'))['jobs'] ?? [];
    }

    /** @param array<int, string> $components */
    public static function siteBackup(string $server, string $domain, array $components): string
    {
        self::forget('wpb', "wpb:$server:$domain");

        return (string) self::call('POST', '/api/wpb/create', compact('server', 'domain', 'components'))['id'];
    }

    /** @param array<int, string> $components */
    public static function siteRestore(string $server, string $domain, string $id, array $components): void
    {
        self::forget('wpb', "wpb:$server:$domain");
        self::call('POST', '/api/wpb/restore', compact('server', 'domain', 'id', 'components') + ['confirm' => 'RESTORE']);
    }

    // ---- WordPress kurulumu

    /** @return array<string, mixed> */
    public static function freeSites(): array
    {
        return self::cached('free', '/api/wp/free', 30);
    }

    /** @return array<string, mixed> */
    public static function template(): array
    {
        return self::cached('template', '/api/template', 30);
    }

    /** @return array<string, mixed> */
    public static function meshAuto(bool $on): array
    {
        self::forget('overview');

        return self::call('POST', '/api/mesh-auto', ['on' => $on]);
    }

    /** Is kuyruga alinir; donen deger is numarasidir. */
    public static function start(string $path, array $data = []): string
    {
        self::forget('overview');

        return (string) (self::call('POST', $path, $data)['job'] ?? '');
    }

    /** @return array<string, mixed> */
    public static function rollback(string $site, string $slug, string $backup, string $kind = 'plugin'): array
    {
        self::forget('overview');
        $res = self::call('POST', '/api/rollback', ['site' => $site, 'slug' => $slug, 'backup' => $backup, 'kind' => $kind]);
        if (empty($res['ok'])) {
            throw new RuntimeException((string) ($res['error'] ?? 'Geri dönülemedi.'));
        }

        return $res;
    }

    /** @param array<string, array{site: string, dev: string}> $items */
    public static function saveMainSites(array $items): int
    {
        self::forget('overview');

        return (int) (self::call('POST', '/api/main-sites', ['items' => $items])['changed'] ?? 0);
    }

    /** @return array<string, mixed> */
    public static function snippets(string $site): array
    {
        return self::call('GET', '/api/snip', ['site' => $site]);
    }

    /** @return array<string, mixed> */
    public static function snippet(string $site, int $id): array
    {
        return self::call('GET', '/api/snip', ['site' => $site, 'id' => $id]);
    }

    /** Site hata verirse motor eski hali geri koyar ve ok=false doner. @return array<string, mixed> */
    public static function snippetDo(string $op, string $site, int $id, array $data = []): array
    {
        return self::call('POST', '/api/snip', ['op' => $op, 'site' => $site, 'id' => $id] + $data);
    }

    /** @return array<int, array<string, mixed>> */
    public static function library(): array
    {
        return self::call('GET', '/api/lib')['rows'] ?? [];
    }

    /** @return array<string, mixed> */
    public static function libraryGet(string $id): array
    {
        return self::call('GET', '/api/lib', ['id' => $id]);
    }

    public static function libraryPut(array $data): string
    {
        return (string) self::call('POST', '/api/lib', $data)['id'];
    }

    public static function libraryDelete(string $id): void
    {
        self::call('POST', '/api/lib', ['op' => 'delete', 'id' => $id]);
    }

    /** AGFO Remote yuklu bilgisayarlar. @return array<string, mixed> */
    public static function computers(): array
    {
        return self::call('GET', '/api/erisim');
    }

    public static function computerBlock(string $id, bool $on): void
    {
        self::call('POST', '/api/erisim', compact('id', 'on'));
    }

    /** Kisiler, siteler ve izinler. @return array<string, mixed> */
    public static function members(): array
    {
        return self::$memo['uye'] ??= self::call('GET', '/api/uye');
    }

    /** @return array<string, mixed> */
    public static function memberDo(string $op, array $data = []): array
    {
        unset(self::$memo['uye']);

        return self::call('POST', '/api/uye', ['op' => $op] + $data);
    }

    /** @return array<int, array<string, mixed>> */
    public static function jobs(): array
    {
        return self::call('GET', '/api/jobs')['jobs'] ?? [];
    }

    /** @return array<string, mixed> */
    public static function job(string $id): array
    {
        return self::call('GET', '/api/job', ['id' => $id]);
    }
}
