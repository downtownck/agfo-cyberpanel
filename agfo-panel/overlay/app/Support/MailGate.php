<?php

namespace App\Support;

use Illuminate\Http\Client\ConnectionException;
use Illuminate\Support\Facades\Http;

/**
 * AGFO Mail Gate istemcisi (127.0.0.1:18127).
 * Purelymail API anahtari Mail Gate'te kalir; panel yalniz kendi istemci anahtariyla istek gonderir.
 */
class MailGate
{
    public const KEY = 'mailgate.key';
    public const BASE = 'http://127.0.0.1:18127/v1/';

    public static function configured(): bool
    {
        return Settings::has(self::KEY);
    }

    /** @return array<string, mixed> */
    public static function call(string $op, array $body = []): array
    {
        $key = Settings::getSecret(self::KEY);
        if (! $key) {
            throw new \RuntimeException('Mail Gate anahtarı kayıtlı değil.');
        }
        try {
            $res = Http::withHeaders([
                'X-Mail-Gate-Key' => $key,
                'X-Mail-Gate-Actor' => (string) (auth()->user()?->email ?? 'panel'),
            ])->timeout(40)->asJson()->post(self::BASE.$op, (object) $body);
        } catch (ConnectionException $e) {
            throw new \RuntimeException('Mail Gate yanıt vermiyor.');
        }
        $json = $res->json();
        if (! is_array($json) || empty($json['ok'])) {
            throw new \RuntimeException((string) ($json['error'] ?? ('HTTP '.$res->status())));
        }

        return (array) ($json['result'] ?? []);
    }

    /** @return array<int, string> */
    public static function domains(): array
    {
        return array_values((array) (self::call('domains')['domains'] ?? []));
    }

    /** @return array<int, string> */
    public static function users(): array
    {
        return array_values((array) (self::call('list')['users'] ?? []));
    }
}
