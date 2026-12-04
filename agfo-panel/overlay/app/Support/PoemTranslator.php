<?php

namespace App\Support;

use Illuminate\Http\Client\ConnectionException;
use Illuminate\Support\Facades\Http;

/**
 * AGFO Poem Translator (WordPress) API istemcisi.
 * Motor eklentide kalir; panel admin-ajax.php?action=agfo_ptr_api uzerinden istek gonderir.
 */
class PoemTranslator
{
    public const URL_KEY = 'poem.url';
    public const TOKEN_KEY = 'poem.token';
    public const TOKEN_RE = '/^ptr2\.[a-f0-9]{32}\.[A-Za-z0-9_-]{64,160}$/';

    public const LANGUAGES = [
        'Türkçe', 'English', 'Deutsch', 'Français', 'Español',
        'Italiano', 'Português', 'العربية', 'فارسی', 'Русский',
        'Ελληνικά', '日本語',
    ];

    public static function configured(): bool
    {
        return Settings::has(self::URL_KEY) && Settings::has(self::TOKEN_KEY);
    }

    public static function url(): string
    {
        return rtrim((string) Settings::get(self::URL_KEY, ''), '/');
    }

    /** @return array<string, string> */
    public static function languageOptions(): array
    {
        return array_combine(self::LANGUAGES, self::LANGUAGES);
    }

    /** @return array<string, mixed> */
    public static function call(string $op, array $payload = [], int $timeout = 30): array
    {
        $base = self::url();
        if ($base === '') {
            throw new \RuntimeException('Poem Translator adresi kayıtlı değil.');
        }
        $token = Settings::getSecret(self::TOKEN_KEY);
        if (! $token) {
            throw new \RuntimeException('API anahtarı kayıtlı değil.');
        }
        @set_time_limit($timeout + 30);
        try {
            $response = Http::withHeaders(['Accept' => 'application/json', 'X-AGFO-PTR-Token' => $token])
                ->timeout($timeout)
                ->connectTimeout(10)
                ->asForm()
                ->post($base.'/wp-admin/admin-ajax.php?action=agfo_ptr_api&op='.rawurlencode($op), $payload);
        } catch (ConnectionException $e) {
            throw new \RuntimeException('Poem Translator\'a ulaşılamadı: '.$e->getMessage());
        }
        $json = $response->json();
        if (! is_array($json)) {
            throw new \RuntimeException('Poem Translator geçersiz yanıt verdi (HTTP '.$response->status().').');
        }
        if (empty($json['success'])) {
            $message = is_array($json['data'] ?? null) ? ($json['data']['message'] ?? null) : null;
            throw new \RuntimeException((string) ($message ?: 'HTTP '.$response->status()));
        }

        return is_array($json['data'] ?? null) ? $json['data'] : [];
    }

    /** @return array<string, mixed> */
    public static function ping(): array
    {
        return self::call('ping');
    }
}
