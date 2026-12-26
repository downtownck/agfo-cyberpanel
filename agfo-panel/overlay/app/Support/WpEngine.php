<?php

namespace App\Support;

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

    /** Motorun saati (sunucu saati) Turkiye saatine cevrilir. */
    public static function local(?string $time): string
    {
        try {
            return $time ? Carbon::parse($time, 'Europe/Berlin')->setTimezone('Europe/Istanbul')->format('d.m.Y H:i') : '';
        } catch (\Throwable) {
            return (string) $time;
        }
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
            $res = $method === 'GET' ? $http->get($path, $data) : $http->asJson()->post($path, $data);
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
    public static function backups(string $site, string $slug = ''): array
    {
        return self::call('GET', '/api/backups', ['site' => $site, 'slug' => $slug]);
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
    public static function rollback(string $site, string $slug, string $backup): array
    {
        self::forget('overview');
        $res = self::call('POST', '/api/rollback', ['site' => $site, 'slug' => $slug, 'backup' => $backup]);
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
