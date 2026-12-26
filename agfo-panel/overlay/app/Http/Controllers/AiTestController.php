<?php

namespace App\Http\Controllers;

use App\Support\AiClient;
use App\Support\AiKeys;
use App\Support\Tailscale;
use Illuminate\Http\JsonResponse;
use Illuminate\Http\Request;
use Illuminate\Support\Facades\DB;
use RuntimeException;
use Symfony\Component\HttpFoundation\StreamedResponse;
use Throwable;

/** AI Test Merkezi: model listesi ve tek modelin calistirilmasi. */
class AiTestController extends Controller
{
    public function models(Request $request): JsonResponse
    {
        abort_unless(Tailscale::current(), 404);

        return response()->json(AiClient::models($request->boolean('yeni')), 200, ['Cache-Control' => 'no-store']);
    }

    public function start(Request $request): JsonResponse
    {
        abort_unless(Tailscale::current(), 404);
        $d = $request->validate(['prompt' => 'required|string|max:200000', 'system' => 'nullable|string|max:20000']);

        return response()->json(['id' => DB::table('ai_tests')->insertGetId(['prompt' => $d['prompt'], 'system' => $d['system'] ?? '', 'created_at' => now(), 'updated_at' => now()])]);
    }

    public function run(Request $request): StreamedResponse
    {
        abort_unless(Tailscale::current(), 404);
        $d = $request->validate(['id' => 'required|integer', 'p' => 'required|string|max:40', 'm' => 'required|string|max:200', 'max' => 'required|integer|between:100,64000', 'effort' => 'nullable|string|max:10']);
        $test = DB::table('ai_tests')->find($d['id']);
        abort_unless($test && isset(AiKeys::PROVIDERS[$d['p']]), 404);
        set_time_limit(660);
        ignore_user_abort(true); // ucreti odenmis yanit gecmise yazilsin

        return response()->stream(function () use ($d, $test): void {
            $last = microtime(true);
            $tick = function () use (&$last): void { // web sunucusu 60 sn sessizlikte keser; JSON oncesi bosluk gecerlidir
                if (microtime(true) - $last > 5) {
                    $last = microtime(true);
                    echo ' ';
                    if (ob_get_level()) {
                        @ob_flush();
                    }
                    flush();
                }
            };
            $row = ['test_id' => $test->id, 'provider' => $d['p'], 'model' => $d['m'], 'created_at' => now(), 'updated_at' => now()];
            $t = microtime(true);
            try {
                $a = AiClient::ask($d['p'], $d['m'], $test->prompt, (string) $test->system, (int) $d['max'], (string) ($d['effort'] ?? ''), $tick);
                $row += ['body' => $a['text'], 'tokens_in' => $a['in'], 'tokens_out' => $a['out'], 'cost' => $a['cost'], 'cut' => $a['cut'], 'effort' => $a['effort']];
            } catch (Throwable $e) {
                if (! $e instanceof RuntimeException || str_starts_with($e::class, 'Illuminate')) {
                    report($e);
                }
                $row += ['error' => $e::class === RuntimeException::class ? $e->getMessage() : 'Sağlayıcı yanıt vermedi.'];
            }
            $row['ms'] = (int) round((microtime(true) - $t) * 1000);
            DB::table('ai_test_results')->insert($row);
            unset($row['created_at'], $row['updated_at']);
            echo json_encode($row, JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES | JSON_INVALID_UTF8_SUBSTITUTE);
        }, 200, ['Content-Type' => 'application/json; charset=utf-8', 'Cache-Control' => 'no-store', 'X-Accel-Buffering' => 'no']);
    }
}
