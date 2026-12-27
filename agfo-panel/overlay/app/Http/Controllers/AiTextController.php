<?php

namespace App\Http\Controllers;

use App\Support\AiClient;
use App\Support\AiTexts;
use App\Support\Tailscale;
use Illuminate\Http\Request;
use Illuminate\Support\Facades\Cache;
use RuntimeException;
use Symfony\Component\HttpFoundation\StreamedResponse;
use Throwable;

/** Metin duzenle: ekranin hazirladigi isi calistirir. Uzun surebilir; yanit beklerken bosluk gonderilir. */
class AiTextController extends Controller
{
    public static function key(string $id): string
    {
        return 'agfo:ai:metin:'.$id;
    }

    public function __invoke(Request $request): StreamedResponse
    {
        abort_unless(Tailscale::current(), 404);
        $id = $request->validate(['id' => 'required|string|size:32|alpha_num'])['id'];
        $job = Cache::pull(self::key($id));
        abort_unless(is_array($job) && $job['user'] === $request->user()->getAuthIdentifier(), 404);
        set_time_limit(660);

        return response()->stream(function () use ($id, $job): void {
            try {
                [$code, $model] = explode('|', $job['model'], 2);
                $a = AiClient::ask($code, $model, $job['messages'], $job['max'], 'low', AiApiController::beat());
                $done = ['text' => AiTexts::clean($a['text']), 'model' => $model, 'cut' => $a['cut']];
            } catch (Throwable $e) {
                report_if($e::class !== RuntimeException::class, $e);
                $done = ['error' => $e::class === RuntimeException::class ? $e->getMessage() : 'Sağlayıcı yanıt vermedi.'];
            }
            Cache::put(self::key($id).':son', $done + ['user' => $job['user']], 600);
            echo '1';
        }, 200, ['Content-Type' => 'text/plain; charset=utf-8', 'Cache-Control' => 'no-store', 'X-Accel-Buffering' => 'no']);
    }
}
