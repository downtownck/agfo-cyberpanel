<?php

namespace App\Http\Controllers;

use App\Support\AiKeys;
use App\Support\Settings;
use Illuminate\Http\JsonResponse;
use Illuminate\Http\Request;
use Symfony\Component\HttpFoundation\IpUtils;

/** AI Manager kopyalarinin anahtarlarini aldigi tek adres. Yalniz AGFO sunucularina yanit verir. */
class AiKeysController extends Controller
{
    public function __invoke(Request $request): JsonResponse
    {
        $ips = array_filter(array_map('trim', explode(',', (string) Settings::get('ai_keys.servers', ''))));
        abort_unless($ips && IpUtils::checkIp((string) $request->server('REMOTE_ADDR'), $ips), 404);
        abort_if(strlen($request->getContent()) > 4096, 413);
        [$data, $status] = AiKeys::answer((string) $request->header('X-AGFO-Site-Key'), $request->getContent());

        return response()->json($data, $status, ['Cache-Control' => 'no-store, private, max-age=0', 'X-LiteSpeed-Cache-Control' => 'no-cache']);
    }
}
