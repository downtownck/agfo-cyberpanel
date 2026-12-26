<?php

namespace App\Support;

use Illuminate\Http\Client\ConnectionException;
use Illuminate\Support\Facades\Cache;
use Illuminate\Support\Facades\Http;

/**
 * AGFO AI Manager (WordPress) Editor API istemcisi.
 * Saglayicilar, anahtarlar ve modeller AI Manager'da kalir; panel yalnizca istek gonderir.
 */
class AiManager
{
    public const URL_KEY = 'ai_manager.url';
    public const TOKEN_KEY = 'ai_manager.token';
    public const TOKEN_RE = '/^agfoed\.\d{1,12}\.[a-z0-9]{8}\.[A-Za-z0-9]{40}$/';

    public static function configured(): bool
    {
        return Settings::has(self::URL_KEY) && Settings::has(self::TOKEN_KEY);
    }

    public static function url(): string
    {
        return rtrim((string) Settings::get(self::URL_KEY, ''), '/');
    }

    /** @return array<string, mixed> */
    public static function ping(?string $url = null): array
    {
        return self::request('get', '/editor/ping', [], $url, false);
    }

    /** @return array<string, mixed> */
    public static function info(bool $fresh = false): array
    {
        if ($fresh) {
            Cache::forget(self::key('info'));
            Cache::forget(self::key('models'));
        }

        return self::remember('info');
    }

    /** @return array<string, mixed> */
    public static function models(): array
    {
        return self::remember('models');
    }

    private static function key(string $what): string
    {
        return 'ai:'.$what.':'.md5(self::url());
    }

    /** Sablon ve model listeleri seyrek degisir; sayfa her acilista uzak siteyi beklemesin. @return array<string, mixed> */
    private static function remember(string $what): array
    {
        return Cache::remember(self::key($what), 600, fn (): array => self::request('get', '/editor/'.$what));
    }

    /** @return array<string, mixed> */
    public static function transform(array $payload): array
    {
        return self::request('post', '/editor/transform', $payload, null, true, 240);
    }

    /** @return array<string, mixed> */
    public static function chat(array $payload): array
    {
        return self::request('post', '/editor/chat', $payload, null, true, 240);
    }

    /** @return array<string, mixed> */
    protected static function request(string $method, string $path, array $payload = [], ?string $url = null, bool $auth = true, int $timeout = 30): array
    {
        $base = rtrim($url ?? self::url(), '/');
        if ($base === '') {
            throw new \RuntimeException('AI Manager adresi kayıtlı değil.');
        }
        @set_time_limit($timeout + 30);
        $headers = ['Accept' => 'application/json'];
        if ($auth) {
            $token = Settings::getSecret(self::TOKEN_KEY);
            if (! $token) {
                throw new \RuntimeException('Bağlantı anahtarı kayıtlı değil.');
            }
            $headers['X-AGFO-Editor-Token'] = $token;
        }
        try {
            $client = Http::withHeaders($headers)->timeout($timeout)->connectTimeout(10);
            $response = $method === 'post'
                ? $client->asJson()->post($base.'/wp-json/agfo-ai/v1'.$path, $payload)
                : $client->get($base.'/wp-json/agfo-ai/v1'.$path, $payload);
        } catch (ConnectionException $e) {
            throw new \RuntimeException('AI Manager\'a ulaşılamadı: '.$e->getMessage());
        }
        $data = $response->json();
        if (! is_array($data)) {
            throw new \RuntimeException('AI Manager geçersiz yanıt verdi (HTTP '.$response->status().').');
        }
        if ($response->failed()) {
            throw new \RuntimeException((string) ($data['message'] ?? ('HTTP '.$response->status())));
        }

        return $data;
    }
}
