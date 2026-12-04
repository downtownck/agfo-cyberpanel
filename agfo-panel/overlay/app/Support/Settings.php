<?php

namespace App\Support;

use Illuminate\Support\Facades\Crypt;
use Illuminate\Support\Facades\DB;

/** Panel ayarlari. Gizli degerler sifreli saklanir ve ekrana geri basilmaz. */
class Settings
{
    public static function get(string $key, ?string $default = null): ?string
    {
        $row = DB::table('agfo_settings')->where('key', $key)->first();

        return $row ? $row->value : $default;
    }

    public static function put(string $key, ?string $value): void
    {
        DB::table('agfo_settings')->updateOrInsert(
            ['key' => $key],
            ['value' => $value, 'updated_at' => now(), 'created_at' => now()]
        );
    }

    public static function getSecret(string $key): ?string
    {
        $value = self::get($key);
        if ($value === null || $value === '') {
            return null;
        }
        try {
            return Crypt::decryptString($value);
        } catch (\Throwable $e) {
            return null;
        }
    }

    public static function putSecret(string $key, string $value): void
    {
        self::put($key, Crypt::encryptString($value));
    }

    public static function has(string $key): bool
    {
        return (string) self::get($key, '') !== '';
    }
}
