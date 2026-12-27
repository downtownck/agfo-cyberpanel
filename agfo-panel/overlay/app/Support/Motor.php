<?php

namespace App\Support;

use Illuminate\Http\Client\ConnectionException;
use Illuminate\Http\Client\PendingRequest;
use Illuminate\Http\Client\Response;
use Illuminate\Support\Facades\Cache;
use Illuminate\Support\Facades\Http;
use RuntimeException;

/** AGFO Motor (CyberPanel'siz sunucu, yalniz yerel). Panel sunucuda is yapmaz; motordan ister. */
class Motor
{
    /** @return array{0: string, 1: string} adres ve anahtar */
    private static function link(): array
    {
        $path = (string) config('agfo.dc_config');
        $c = is_readable($path) ? ((include $path)['modules']['agfo'] ?? []) : [];
        $url = (string) ($c['dm_url'] ?? '');
        if (! preg_match('#^http://127\.0\.0\.1:\d+$#D', $url) || ($c['dm_token'] ?? '') === '') {
            throw new RuntimeException('Bu sunucuda AGFO Motor yok.');
        }

        return [$url, (string) $c['dm_token']];
    }

    private static function send(\Closure $do, int $timeout): Response
    {
        [$url, $token] = self::link();
        try {
            $r = $do(Http::baseUrl($url)->withHeaders(['X-AGFO-Token' => $token])->withOptions(['allow_redirects' => false])->connectTimeout(3)->timeout($timeout));
        } catch (ConnectionException) {
            throw new RuntimeException('Motor yanıt vermedi.');
        }
        if (! $r->successful()) {
            throw new RuntimeException((string) ($r->json('error') ?? 'HTTP '.$r->status()));
        }

        return $r;
    }

    /** @return array<string, mixed> */
    public static function get(string $path, array $query = []): array
    {
        return (array) self::send(fn (PendingRequest $h): Response => $h->get($path, $query), 20)->json();
    }

    /** @return array<string, mixed> */
    public static function post(string $path, array $data): array
    {
        $out = (array) self::send(fn (PendingRequest $h): Response => $h->asJson()->post($path, $data), 50)->json();
        Cache::forget('dc:dm:/inventory'); // Siteler listesi

        return $out;
    }

    /** Veritabaninin sikistirilmis yedegi. */
    public static function dump(string $domain, string $db): string
    {
        set_time_limit(660);

        return self::send(fn (PendingRequest $h): Response => $h->asJson()->post('/site/db/dump', ['domain' => $domain, 'db' => $db]), 600)->body();
    }
}
