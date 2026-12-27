<?php

namespace App\Support;

use Illuminate\Http\Client\Pool;
use Illuminate\Support\Facades\Cache;
use Illuminate\Support\Facades\Crypt;
use Illuminate\Support\Facades\DB;
use Illuminate\Support\Facades\Http;
use RuntimeException;
use Throwable;

/**
 * AI Manager kopyalarinin anahtar merkezi. Sitelerdeki AI Manager 18.17.0+ ile ayni dili konusur:
 *   POST {panel}/wp-json/agfo-ai/v1/hub/keys    site -> panel, site anahtariyla
 *   POST {site}/wp-json/agfo-ai/v1/hub/notify   panel -> site, "yeniden al"
 * Site anahtarinin yalniz ozeti saklanir; saglayici anahtarlari sifreli durur ve ekrana basilmaz.
 */
class AiKeys
{
    public const TOKEN_RE = '/^agfosk\.([a-z0-9]{10})\.([A-Za-z0-9]{40})$/D';

    public const PROVIDERS = [
        'openai' => 'OpenAI', 'claude' => 'Claude', 'gemini' => 'Gemini', 'openrouter' => 'OpenRouter', 'groq' => 'Groq',
        'deepseek' => 'DeepSeek', 'deepinfra' => 'DeepInfra', 'llama_together' => 'Together.ai', 'nvidia' => 'NVIDIA NIM',
        'bedrock' => 'Amazon Bedrock', 'freellmapi' => 'FreeLLMAPI', 'fal' => 'fal.ai', 'elevenlabs' => 'ElevenLabs',
        'minimax' => 'MiniMax', 'ema' => 'EMA Lightning',
    ];

    /** Anahtariyla birlikte adres ya da bolge isteyenler; adresi bilinmeyen anahtar siteye gonderilmez. */
    public const ADDRESSED = ['freellmapi', 'ema', 'bedrock'];

    /** Ucretsiz denenebilenler: yalniz anahtari dogrulayan okuma adresi. */
    private const TESTS = [
        'openai' => ['https://api.openai.com/v1/models', 'Authorization', 'Bearer '],
        'claude' => ['https://api.anthropic.com/v1/models', 'x-api-key', ''],
        'gemini' => ['https://generativelanguage.googleapis.com/v1beta/models', 'x-goog-api-key', ''],
        'openrouter' => ['https://openrouter.ai/api/v1/key', 'Authorization', 'Bearer '],
        'groq' => ['https://api.groq.com/openai/v1/models', 'Authorization', 'Bearer '],
        'deepseek' => ['https://api.deepseek.com/models', 'Authorization', 'Bearer '],
        'llama_together' => ['https://api.together.xyz/v1/models', 'Authorization', 'Bearer '],
        'elevenlabs' => ['https://api.elevenlabs.io/v1/models', 'xi-api-key', ''],
    ];

    /* ---- Saglayici anahtarlari ---- */

    /** @return array<string, array<string, mixed>> */
    public static function keys(): array
    {
        $out = [];
        foreach (DB::table('ai_keys')->get() as $r) {
            $out[$r->code] = ['code' => $r->code, 'label' => self::PROVIDERS[$r->code] ?? $r->code, 'secret' => self::plain($r->secret),
                'addr' => $r->addr, 'addr_in' => $r->addr_in, 'updated_at' => $r->updated_at];
        }

        return array_replace(array_intersect_key(array_fill_keys(array_keys(self::PROVIDERS), null), $out), $out);
    }

    private static function plain(string $box): string
    {
        try {
            return Crypt::decryptString($box);
        } catch (Throwable) {
            return '';
        }
    }

    public static function mask(string $key): string
    {
        return $key === '' ? 'Okunamıyor' : '•••• '.(strlen($key) >= 16 ? substr($key, -4) : '');
    }

    public static function put(string $code, ?string $key, string $addr = '', string $addrIn = ''): void
    {
        if (! isset(self::PROVIDERS[$code])) {
            throw new RuntimeException('Bilinmeyen sağlayıcı.');
        }
        $key = trim((string) $key);
        if (strlen($key) > 4000 || preg_match('/[\x00-\x20]/', $key)) {
            throw new RuntimeException('Anahtar boşluk içeremez.');
        }
        $row = ['addr' => trim($addr), 'addr_in' => trim($addrIn), 'updated_at' => now()];
        if ($key !== '') {
            $row['secret'] = Crypt::encryptString($key);
        }
        if (DB::table('ai_keys')->where('code', $code)->exists()) {
            DB::table('ai_keys')->where('code', $code)->update($row);
        } elseif ($key === '') {
            throw new RuntimeException('Anahtar gerekli.');
        } else {
            DB::table('ai_keys')->insert($row + ['code' => $code, 'created_at' => now()]);
        }
    }

    public static function forget(string $code): void
    {
        DB::table('ai_keys')->where('code', $code)->delete();
    }

    public static function testable(string $code): bool
    {
        return isset(self::TESTS[$code]);
    }

    /** Anahtari saglayicida ucretsiz bir okuma ile dogrular. Hata metnine anahtar girmez. */
    public static function test(string $code): bool
    {
        [$url, $header, $prefix] = self::TESTS[$code];
        $r = Http::timeout(20)->withOptions(['allow_redirects' => false])
            ->withHeaders([$header => $prefix.(self::keys()[$code]['secret'] ?? ''), 'anthropic-version' => '2023-06-01'])->get($url);
        if (! $r->successful() && ! in_array($r->status(), [400, 401, 403], true)) {
            throw new RuntimeException('Sağlayıcı yanıt vermedi (HTTP '.$r->status().').');
        }

        return $r->successful();
    }

    /** @return array{keys: array<string, string>, settings: array<string, string>} */
    public static function payload(bool $inside): array
    {
        $out = ['keys' => [], 'settings' => []];
        foreach (self::keys() as $code => $k) {
            $addr = $inside && $k['addr_in'] !== '' ? $k['addr_in'] : $k['addr'];
            $need = in_array($code, self::ADDRESSED, true);
            if ($k['secret'] === '' || ($need && $addr === '')) {
                continue;
            }
            $out['keys'][$code] = $k['secret'];
            if ($need) {
                $out['settings'][$code] = $addr;
            }
        }

        return $out;
    }

    public static function rev(array $payload): string
    {
        return substr(hash_hmac('sha256', json_encode($payload), self::salt('rev')), 0, 32);
    }

    private static function salt(string $use): string
    {
        return hash_hmac('sha256', 'agfo-ai-keys-'.$use, (string) config('app.key'));
    }

    /* ---- Siteler ---- */

    /** @return array<string, array<string, mixed>> site => kayit (en son kullanilan anahtar) */
    public static function sites(): array
    {
        $out = [];
        $rev = [self::rev(self::payload(false)), self::rev(self::payload(true))];
        foreach (DB::table('ai_key_sites')->where('status', '!=', 'removed')->orderBy('created_at')->get() as $r) {
            if (! isset($out[$r->host]) || $r->seen_at || ! $out[$r->host]['seen_at']) {
                $out[$r->host] = (array) $r + ['current' => $r->rev !== '' && $r->rev === $rev[(int) $r->inside]];
            }
        }
        ksort($out);

        return $out;
    }

    public static function host(string $host): string
    {
        $host = preg_replace(['#^https?://#', '#[/:?\#].*$#', '#^www\.#'], '', strtolower(trim($host)));

        return preg_match('/^(?=.{4,190}$)([a-z0-9]([a-z0-9-]*[a-z0-9])?\.)+[a-z]{2,63}$/D', $host) ? $host : '';
    }

    /** Yeni site anahtari; bir daha okunamaz. Eskisi, site yenisini kullaninca biter. */
    public static function issue(string $host): string
    {
        if (($host = self::host($host)) === '') {
            throw new RuntimeException('Geçerli bir site adresi girin.');
        }
        $pick = function (string $chars, int $n): string {
            for ($out = ''; $n > 0; $n--) {
                $out .= $chars[random_int(0, strlen($chars) - 1)];
            }

            return $out;
        };
        $id = $pick('abcdefghijkmnopqrstuvwxyz23456789', 10);
        $secret = $pick('ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789', 40);
        DB::table('ai_key_sites')->insert(['id' => $id, 'host' => $host, 'hash' => hash_hmac('sha256', $secret, self::salt('site')),
            'notify' => Crypt::encryptString(hash_hmac('sha256', 'agfo-key-hub-notify', $secret)), 'status' => 'active', 'created_at' => now(), 'updated_at' => now()]);

        return 'agfosk.'.$id.'.'.$secret;
    }

    public static function status(string $host, string $status): void
    {
        DB::table('ai_key_sites')->where('host', $host)->where('status', '!=', 'removed')->update(['status' => $status, 'updated_at' => now()]);
    }

    /** Sitenin "anahtarlari ver" istegi. @return array{0: array<string, mixed>, 1: int} */
    public static function answer(string $token, string $raw): array
    {
        $deny = [['code' => 'agfo_hub_denied', 'message' => 'Site anahtarı kabul edilmedi.', 'data' => ['status' => 401]], 401];
        if (! preg_match(self::TOKEN_RE, $token, $m)) {
            return $deny;
        }
        $row = DB::table('ai_key_sites')->where('id', $m[1])->first();
        if (! hash_equals($row->hash ?? str_repeat('0', 64), hash_hmac('sha256', $m[2], self::salt('site'))) || ! $row) {
            return $deny;
        }
        $body = json_decode($raw, true);
        if (! is_array($body) || ($body['host'] ?? null) !== $row->host) {
            return [['code' => 'agfo_hub_host', 'message' => 'Bu anahtar başka bir siteye ait.', 'data' => ['status' => 403]], 403];
        }
        $home = (string) Settings::get('ai_keys.home', '');
        $inside = $home !== '' && is_string($body['server'] ?? null) && hash_equals($home, $body['server']);
        $seen = ['seen_at' => now(), 'inside' => $inside, 'error' => '', 'rev' => '',
            'version' => preg_match('/^[0-9][0-9.]{0,19}$/', (string) (is_string($body['version'] ?? null) ? $body['version'] : '')) ? $body['version'] : ''];
        if ($row->status !== 'active') {
            DB::table('ai_key_sites')->where('id', $row->id)->update($seen);

            return [['status' => 'closed'], 200];
        }
        $payload = self::payload($inside);
        $seen['rev'] = self::rev($payload);
        DB::table('ai_key_sites')->where('id', $row->id)->update($seen);
        DB::table('ai_key_sites')->where('host', $row->host)->where('id', '!=', $row->id)->where('created_at', '<=', $row->created_at)->update(['status' => 'removed']);
        if (is_string($body['rev'] ?? null) && hash_equals($seen['rev'], $body['rev'])) {
            return [['status' => 'same'], 200];
        }
        $json = json_encode(['keys' => (object) $payload['keys'], 'settings' => (object) $payload['settings']], JSON_THROW_ON_ERROR);

        return [['status' => 'ok', 'rev' => $seen['rev'], 'box' => self::seal($json, $m[2], $row->host.'|'.$seen['rev'])], 200];
    }

    private static function seal(string $plain, string $material, string $context): string
    {
        $iv = random_bytes(12);
        $tag = '';
        $enc = openssl_encrypt($plain, 'aes-256-gcm', hash_hmac('sha256', 'agfo-key-hub-seal', $material, true), OPENSSL_RAW_DATA, $iv, $tag, $context);

        return base64_encode($iv.$tag.$enc);
    }

    public static function open(string $box, string $material, string $context): string
    {
        $raw = (string) base64_decode(strtr($box, '-_', '+/'));

        return strlen($raw) < 29 ? '' : (string) openssl_decrypt(substr($raw, 28), 'aes-256-gcm', hash_hmac('sha256', 'agfo-key-hub-seal', $material, true), OPENSSL_RAW_DATA, substr($raw, 0, 12), substr($raw, 12, 16), $context);
    }

    /**
     * Sitelere "yeniden al" der; site kendi anahtariyla panelden ceker.
     *
     * @param  array<int, string>|null  $hosts  null: hepsi
     * @return array<string, string> site => ok | same | closed | hata metni
     */
    public static function notify(?array $hosts = null): array
    {
        $rows = array_filter(self::sites(), fn (array $r): bool => $hosts === null ? (bool) $r['seen_at'] : in_array($r['host'], $hosts, true));
        $out = [];
        foreach (array_chunk($rows, 5) as $part) {
            $answers = Http::pool(function (Pool $pool) use ($part): void {
                foreach ($part as $r) {
                    $json = json_encode(['target' => $r['host'], 'nonce' => bin2hex(random_bytes(12))]);
                    $time = (string) time();
                    $pool->as($r['host'])->timeout(30)->connectTimeout(8)->withOptions(['allow_redirects' => false])
                        ->withHeaders(['X-AGFO-Site' => (string) parse_url((string) config('app.url'), PHP_URL_HOST), 'X-AGFO-Time' => $time,
                            'X-AGFO-Signature' => hash_hmac('sha256', "notify\n$time\n$json", self::plain($r['notify']))])
                        ->withBody($json, 'application/json')->post('https://'.$r['host'].'/wp-json/agfo-ai/v1/hub/notify');
                }
            });
            foreach ($part as $r) {
                $a = $answers[$r['host']] ?? null;
                if ($a instanceof \Illuminate\Http\Client\Response) {
                    $done = $a->status() === 200 && is_string($a->json('status'));
                    $out[$r['host']] = $done ? $a->json('status') : mb_substr((string) ($a->json('message') ?: 'HTTP '.$a->status()), 0, 200);
                } else {
                    $done = false;
                    $out[$r['host']] = 'Site yanıt vermedi';
                }
                DB::table('ai_key_sites')->where('id', $r['id'])->update(['error' => $done ? '' : $out[$r['host']]]);
            }
        }

        return $out;
    }

    /* ---- Baska bir panelin anahtar merkezine bagli panel ---- */

    /** Bagli oldugu merkez; bossa bu panelin anahtarlari kendisindedir. */
    public static function hub(): string
    {
        return (string) Settings::get('ai_keys.hub', '');
    }

    public static function connect(string $hub, string $token): string
    {
        $host = self::host($hub);
        if ($host === '' || $host === parse_url((string) config('app.url'), PHP_URL_HOST)) {
            throw new RuntimeException('Geçerli bir merkez adresi girin.');
        }
        if (! preg_match(self::TOKEN_RE, trim($token))) {
            throw new RuntimeException('Site anahtarı geçersiz.');
        }
        if (self::hub() === '' && self::keys()) {
            throw new RuntimeException('Bu panelin kendi anahtarları var.');
        }
        self::fetch('https://'.$host, trim($token), '');
        Settings::putSecret('ai_keys.hub_token', trim($token));
        Settings::put('ai_keys.hub', 'https://'.$host);

        return $host;
    }

    /** Merkezden yeniden alir. Ulasilamazsa eldeki anahtarlar kalir. */
    public static function pull(): string
    {
        try {
            $r = self::fetch(self::hub(), (string) Settings::getSecret('ai_keys.hub_token'), (string) Settings::get('ai_keys.hub_rev', ''));
            Settings::put('ai_keys.hub_error', $r === 'closed' ? 'Merkez bu paneli kapattı' : '');

            return $r;
        } catch (Throwable $e) {
            $text = $e instanceof \Illuminate\Http\Client\ConnectionException ? 'Merkeze ulaşılamadı.' : ($e instanceof RuntimeException ? $e->getMessage() : 'Beklenmeyen hata');
            Settings::put('ai_keys.hub_error', $text);
            throw new RuntimeException($text);
        }
    }

    /** Anahtarlar panelde kalir ve buradan yonetilir. */
    public static function unlink(): void
    {
        DB::table('agfo_settings')->whereIn('key', ['ai_keys.hub', 'ai_keys.hub_token', 'ai_keys.hub_rev', 'ai_keys.hub_seen', 'ai_keys.hub_error'])->delete();
    }

    /** @return string ok | same | closed */
    private static function fetch(string $hub, string $token, string $rev): string
    {
        if ($hub === '' || ! preg_match(self::TOKEN_RE, $token, $m)) {
            throw new RuntimeException('Merkez bağlantısı yok.');
        }
        $host = self::host((string) config('app.url'));
        $r = Http::timeout(20)->connectTimeout(8)->withOptions(['allow_redirects' => false])->withHeaders(['X-AGFO-Site-Key' => $token])
            ->post($hub.'/wp-json/agfo-ai/v1/hub/keys', ['host' => $host, 'server' => '', 'version' => '', 'rev' => $rev]);
        $status = $r->status() === 200 ? (string) $r->json('status') : '';
        if ($status === 'same') {
            Settings::put('ai_keys.hub_seen', (string) now());

            return $status;
        }
        $d = $status === 'ok' ? json_decode(self::open((string) $r->json('box'), $m[2], $host.'|'.$r->json('rev')), true) : null;
        if ($status !== 'closed' && ! is_array($d['keys'] ?? null)) {
            throw new RuntimeException('Merkez anahtarları vermedi: '.mb_substr((string) ($r->json('message') ?: 'HTTP '.$r->status()), 0, 160));
        }
        $keys = array_intersect_key($d['keys'] ?? [], self::PROVIDERS);
        DB::transaction(function () use ($keys, $d): void {
            DB::table('ai_keys')->whereNotIn('code', array_keys($keys))->delete();
            foreach ($keys as $code => $key) {
                self::put($code, (string) $key, (string) ($d['settings'][$code] ?? ''));
            }
        });
        Settings::put('ai_keys.hub_rev', $status === 'ok' ? (string) $r->json('rev') : '');
        Settings::put('ai_keys.hub_seen', (string) now());
        Cache::forget('agfo:ai:modeller');

        return $status;
    }

    /** Eski merkezden bir kez alir. Panelde kayitli anahtarin uzerine yazmaz. @return array<int, string> alinanlar */
    public static function import(string $hub, string $token, string $home): array
    {
        if (! preg_match(self::TOKEN_RE, $token, $m)) {
            throw new RuntimeException('Site anahtarı geçersiz.');
        }
        $host = (string) parse_url((string) config('app.url'), PHP_URL_HOST);
        $pull = function (string $server) use ($hub, $token, $m, $host): array {
            $r = Http::timeout(30)->withOptions(['allow_redirects' => false])->withHeaders(['X-AGFO-Site-Key' => $token])
                ->post($hub.'/wp-json/agfo-ai/v1/hub/keys', ['host' => $host, 'server' => $server, 'version' => '18.17.1', 'rev' => '']);
            $d = json_decode(self::open((string) $r->json('box'), $m[2], $host.'|'.$r->json('rev')), true);
            if ($r->status() !== 200 || ! is_array($d['keys'] ?? null)) {
                throw new RuntimeException('Eski merkez anahtarları vermedi (HTTP '.$r->status().').');
            }

            return $d;
        };
        $out = $pull('');
        $in = $pull($home);
        $have = self::keys();
        $done = [];
        foreach (array_replace($in['keys'], $out['keys']) as $code => $key) {
            if (isset(self::PROVIDERS[$code]) && ! isset($have[$code])) {
                $a = (string) ($out['settings'][$code] ?? '');
                $b = (string) ($in['settings'][$code] ?? '');
                self::put($code, $key, $a, $b === $a ? '' : $b);
                $done[] = $code;
            }
        }
        Settings::put('ai_keys.home', $home);

        return $done;
    }
}
