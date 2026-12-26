<?php

namespace App\Support;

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

    public const SERVERS = ['netcup' => 'Netcup', 'hetzner' => 'Hetzner'];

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
        return Cache::remember('wpcc:'.$name, $seconds, fn () => self::call('GET', $path));
    }

    public static function forget(string ...$names): void
    {
        foreach ($names as $name) {
            Cache::forget('wpcc:'.$name);
        }
    }

    /** @return array<string, mixed> */
    public static function guard(): array
    {
        return self::cached('guard', '/api/guard');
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
    public static function recovery(): array
    {
        return self::cached('recovery', '/api/rec/sites');
    }

    /** @return array<string, mixed> */
    public static function recoveryStatus(string $server, string $site): array
    {
        return Cache::remember('wpcc:rec:'.$site, 60, fn () => self::call('GET', '/api/rec/status', ['server' => $server, 'site' => $site]));
    }

    /** @return array<string, mixed> */
    public static function recoveryDo(string $server, string $site, string $op, string $plugin = ''): array
    {
        self::forget('recovery', 'rec:'.$site);

        return self::call('POST', '/api/rec/action', compact('server', 'site', 'op', 'plugin'));
    }
}
