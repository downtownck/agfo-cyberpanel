<?php

namespace App\Support\Siir;

use App\Support\AiClient;
use Illuminate\Support\Facades\DB;
use RuntimeException;

/**
 * Siir motoru panelde calisir: arada WordPress yoktur, AI istekleri panelin kendi motoruna gider.
 * Vezin, kafiye ve kalite denetimi Poem Translator 5.5.0 kodunun aynisidir ("siir kur" ile storage altina yazilir).
 * Uzun islemler arka planda "siir calis <no>" ile yurur; ekran sonucu siir_isler tablosundan okur.
 */
class SiirMotor
{
    private const OPS = [
        'generate' => 'ajax_generate', 'translate' => 'ajax_translate', 'chat' => 'ajax_poem_chat',
        'archive_list' => 'ajax_arch_list', 'archive_get' => 'ajax_arch_get',
    ];

    private const LONG = ['generate', 'translate', 'chat'];

    private const PHP = '/usr/local/lsws/lsphp84/bin/php';

    public static function path(): string
    {
        return storage_path('app/siir/motor.php');
    }

    public static function ready(): bool
    {
        return is_file(self::path());
    }

    /** Eklenti dosyasini panel motoruna cevirir; beklenen kalip degismisse yazmaz. */
    public static function convert(string $src): string
    {
        $swap = [
            "require_once AGFO_PTR_PATH . 'includes/class-agfo-ptr-native-tracker.php';" => '',
            "define( 'AGFO_PTR_VERSION', '5.5.0' );" => '',
            "define( 'AGFO_PTR_PATH', plugin_dir_path( __FILE__ ) );" => '',
            "define( 'AGFO_PTR_URL', plugin_dir_url( __FILE__ ) );" => '',
            'private function ai_request( $system, $user, $max_tokens = 4000, $timeout = 120, $purpose = \'quality\', $expect_json = true ) {' => 'private function ai_request( $system, $user, $max_tokens = 4000, $timeout = 120, $purpose = \'quality\', $expect_json = true ) {'
                ."\n\t\t\$profile = \$this->ai_purpose_profile( \$purpose );"
                ."\n\t\treturn \\App\\Support\\Siir\\SiirMotor::ask( (string) \$system, (string) \$user, (int) \$max_tokens, (string) \$profile['reasoning_effort'], (bool) \$expect_json );"
                ."\n\t}\n\n\tprivate function ai_request_wp( \$system, \$user, \$max_tokens = 4000, \$timeout = 120, \$purpose = 'quality', \$expect_json = true ) {",
        ];
        foreach ($swap as $from => $to) {
            if (substr_count($src, $from) !== 1) {
                throw new RuntimeException('Motor dosyası beklenen sürüm değil: '.mb_substr($from, 0, 60));
            }
            $src = str_replace($from, $to, $src);
        }

        return $src;
    }

    /**
     * @param  array<string, mixed>  $payload
     * @return array<string, mixed>
     */
    public static function run(string $op, array $payload = []): array
    {
        $method = self::OPS[$op] ?? throw new RuntimeException('Bilinmeyen işlem.');
        self::load();
        $keep = $_POST;
        $_POST = array_map(fn ($v) => is_scalar($v) ? (string) $v : $v, $payload) + ['nonce' => '1'] + ($op === 'generate' ? ['direct_mode' => '1'] : []);
        try {
            \AGFO_Poem_Translator::instance()->$method();
        } catch (SiirYanit $y) {
            if (! $y->ok) {
                throw new RuntimeException($y->getMessage() ?: 'İşlem tamamlanamadı.');
            }

            return $y->data;
        } finally {
            $_POST = $keep;
        }
        throw new RuntimeException('Motor yanıt vermedi.');
    }

    private static function load(): void
    {
        if (class_exists('AGFO_Poem_Translator', false)) {
            return;
        }
        if (! self::ready()) {
            throw new RuntimeException('Şiir motoru kurulu değil.');
        }
        require_once __DIR__.'/uyum.php';
        require_once self::path();
    }

    /** Motorun AI istegi. Bos ya da kesik yanitta bir kez daha genis butceyle denenir (eklentideki kural). */
    public static function ask(string $system, string $user, int $max, string $effort, bool $json): string|\WP_Error
    {
        [$code, $model] = explode('|', AiClient::defaultModel(), 2);
        $messages = [['role' => 'system', 'content' => $system], ['role' => 'user', 'content' => $user]];
        $max = max(512, $max);
        for ($i = 0; $i < 2; $i++) {
            try {
                $r = AiClient::ask($code, $model, $messages, $max, $effort, null, $json, 280);
                if ($r['text'] !== '' && ! $r['cut']) {
                    return $r['text'];
                }
            } catch (\Throwable $e) {
                if ($e->getMessage() !== 'Model boş yanıt verdi.') {
                    return new \WP_Error('ai', 'AI isteği başarısız: '.$e->getMessage());
                }
            }
            $max = min(32000, max($max * 2, 8000));
            $effort = 'low';
        }

        return new \WP_Error('ai_empty', 'AI yanıtı boş ya da yarım kaldı. Model: '.$model);
    }

    /* ---- Arka plan isleri ---- */

    /** @param  array<string, mixed>  $payload */
    public static function start(string $op, array $payload): int
    {
        if (! in_array($op, self::LONG, true)) {
            throw new RuntimeException('Bilinmeyen işlem.');
        }
        if (! self::ready()) {
            throw new RuntimeException('Şiir motoru kurulu değil.');
        }
        DB::table('siir_isler')->where('created_at', '<', now()->subDays(30))->delete();
        $id = (int) DB::table('siir_isler')->insertGetId([
            'op' => $op, 'state' => 'queued', 'payload' => json_encode($payload, JSON_UNESCAPED_UNICODE), 'created_at' => now(), 'updated_at' => now(),
        ]);
        $php = is_executable(self::PHP) ? self::PHP : PHP_BINARY;
        exec(sprintf('setsid nohup %s %s siir calis %d >> %s 2>&1 < /dev/null &', escapeshellarg($php), escapeshellarg(base_path('artisan')), $id, escapeshellarg(storage_path('logs/siir.log'))));

        return $id;
    }

    public static function work(int $id): bool
    {
        $job = DB::table('siir_isler')->where('id', $id)->first();
        if (! $job || DB::table('siir_isler')->where(['id' => $id, 'state' => 'queued'])->update(['state' => 'running', 'updated_at' => now()]) !== 1) {
            return false;
        }
        try {
            $res = self::run($job->op, (array) json_decode((string) $job->payload, true));
            $set = ['state' => 'done', 'result' => json_encode($res, JSON_UNESCAPED_UNICODE | JSON_INVALID_UTF8_SUBSTITUTE)];
        } catch (\Throwable $e) {
            $set = ['state' => 'failed', 'error' => mb_substr($e->getMessage(), 0, 900)];
        }
        DB::table('siir_isler')->where('id', $id)->update($set + ['updated_at' => now()]);

        return $set['state'] === 'done';
    }

    /** @return array{state: string, result: array<string, mixed>, error: string, seconds: int} */
    public static function job(int $id, string $op): array
    {
        $job = DB::table('siir_isler')->where(['id' => $id, 'op' => $op])->first();
        if (! $job) {
            return ['state' => 'failed', 'result' => [], 'error' => 'İş bulunamadı.', 'seconds' => 0];
        }
        $age = (int) abs(now()->diffInSeconds($job->updated_at));
        $dead = match ($job->state) {
            'queued' => $age > 60 ? 'Şiir motoru başlatılamadı.' : '',
            'running' => $age > 1800 ? 'İşlem yarıda kaldı.' : '',
            default => '',
        };

        return ['state' => $dead !== '' ? 'failed' : $job->state, 'result' => (array) json_decode((string) $job->result, true),
            'error' => $dead ?: (string) $job->error, 'seconds' => (int) abs(now()->diffInSeconds($job->created_at))];
    }
}
