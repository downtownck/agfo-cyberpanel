<?php

namespace App\Support;

use Illuminate\Support\Facades\DB;

/** Panelin AI motorunu kullanan uygulamalar. Saglayici anahtari almazlar; tek tek kapatilabilirler. */
class AiApps
{
    private static function hash(string $secret): string
    {
        return hash_hmac('sha256', $secret, hash_hmac('sha256', 'agfo-ai-apps', (string) config('app.key')));
    }

    /** Yeni uygulama anahtari; bir daha okunamaz. */
    public static function issue(string $name): string
    {
        $id = substr(bin2hex(random_bytes(5)), 0, 10);
        $secret = bin2hex(random_bytes(24));
        DB::table('ai_apps')->insert(['id' => $id, 'name' => mb_substr(trim($name), 0, 120), 'hash' => self::hash($secret), 'created_at' => now(), 'updated_at' => now()]);

        return 'agfoap.'.$id.'.'.$secret;
    }

    public static function find(string $token): ?object
    {
        if (! preg_match('/^agfoap\.([a-f0-9]{10})\.([a-f0-9]{48})$/D', $token, $m)) {
            return null;
        }
        $row = DB::table('ai_apps')->where('id', $m[1])->first();

        return $row && hash_equals($row->hash, self::hash($m[2])) && $row->status === 'active' ? $row : null;
    }

    public static function used(string $id, string $model, string $error = ''): void
    {
        DB::table('ai_apps')->where('id', $id)->update(['calls' => DB::raw('calls + 1'), 'last_model' => mb_substr($model, 0, 240), 'last_error' => mb_substr($error, 0, 300), 'seen_at' => now()]);
    }
}
