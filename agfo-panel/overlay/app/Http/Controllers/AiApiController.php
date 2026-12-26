<?php

namespace App\Http\Controllers;

use App\Support\AiApps;
use App\Support\AiClient;
use App\Support\Settings;
use Illuminate\Http\JsonResponse;
use Illuminate\Http\Request;
use RuntimeException;
use Symfony\Component\HttpFoundation\IpUtils;
use Symfony\Component\HttpFoundation\StreamedResponse;
use Throwable;

/** Panelin AI motoru, AGFO uygulamalarina OpenAI bicimiyle. Model adi "saglayici|model" yazilir. */
class AiApiController extends Controller
{
    private function app(Request $request): object
    {
        $ips = array_filter(array_map('trim', explode(',', (string) Settings::get('ai_keys.servers', ''))));
        abort_unless(IpUtils::checkIp((string) $request->server('REMOTE_ADDR'), ['127.0.0.1', '::1', ...$ips]), 404);
        abort_unless($app = AiApps::find((string) $request->bearerToken()), 401, 'Uygulama anahtarı kabul edilmedi.');

        return $app;
    }

    public function models(Request $request): JsonResponse
    {
        $this->app($request);

        return response()->json(['object' => 'list', 'data' => array_map(fn (array $m): array => ['id' => $m['p'].'|'.$m['m'], 'object' => 'model', 'owned_by' => $m['l'], 'created' => $m['t']],
            AiClient::models($request->boolean('refresh'))['models'])], 200, ['Cache-Control' => 'no-store']);
    }

    public function chat(Request $request): StreamedResponse
    {
        $app = $this->app($request);
        $d = (array) json_decode($request->getContent(), true);
        [$code, $model] = explode('|', (string) ($d['model'] ?? ''), 2) + [1 => ''];
        $messages = [];
        foreach (is_array($d['messages'] ?? null) ? $d['messages'] : [] as $m) {
            abort_unless(is_array($m) && in_array($m['role'] ?? '', ['system', 'user', 'assistant'], true) && is_string($m['content'] ?? null), 400, 'messages geçersiz.');
            $messages[] = ['role' => $m['role'], 'content' => $m['content']];
        }
        abort_if($model === '' || ! $messages, 400, 'model ve messages gerekli.');
        $max = min(64000, max(100, (int) ($d['max_completion_tokens'] ?? $d['max_tokens'] ?? 8000)));
        $effort = (string) ($d['reasoning_effort'] ?? '');
        $json = ($d['response_format']['type'] ?? '') === 'json_object';
        set_time_limit(660);

        return response()->stream(function () use ($app, $code, $model, $messages, $max, $effort, $json): void {
            try {
                $a = AiClient::ask($code, $model, $messages, $max, $effort, self::beat(), $json);
                AiApps::used($app->id, $code.'|'.$model);
                echo json_encode(['object' => 'chat.completion', 'created' => time(), 'model' => $code.'|'.$model,
                    'choices' => [['index' => 0, 'message' => ['role' => 'assistant', 'content' => $a['text']], 'finish_reason' => $a['cut'] ? 'length' : 'stop']],
                    'usage' => ['prompt_tokens' => $a['in'], 'completion_tokens' => $a['out'], 'cost' => $a['cost']]], JSON_UNESCAPED_UNICODE | JSON_INVALID_UTF8_SUBSTITUTE);
            } catch (Throwable $e) {
                report_if($e::class !== RuntimeException::class, $e);
                $text = $e::class === RuntimeException::class ? $e->getMessage() : 'Sağlayıcı yanıt vermedi.';
                AiApps::used($app->id, $code.'|'.$model, $text);
                echo json_encode(['error' => ['message' => $text]], JSON_UNESCAPED_UNICODE | JSON_INVALID_UTF8_SUBSTITUTE);
            }
        }, 200, ['Content-Type' => 'application/json; charset=utf-8', 'Cache-Control' => 'no-store', 'X-Accel-Buffering' => 'no']);
    }

    /** Web sunucusu 60 sn sessizlikte keser; JSON oncesi bosluk gecerlidir. */
    public static function beat(): \Closure
    {
        $last = microtime(true);

        return function () use (&$last): void {
            if (microtime(true) - $last > 5) {
                $last = microtime(true);
                echo ' ';
                if (ob_get_level()) {
                    @ob_flush();
                }
                flush();
            }
        };
    }
}
