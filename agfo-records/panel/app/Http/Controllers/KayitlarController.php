<?php

namespace App\Http\Controllers;

use App\Support\Settings;
use App\Support\Tailscale;
use Illuminate\Http\Client\PendingRequest;
use Illuminate\Http\Request;
use Illuminate\Http\Response;
use Illuminate\Support\Facades\Http;
use Throwable;

/** AGFO Kayitlar servisine yerel baglanti (yalniz 127.0.0.1). Panelde oturum acan yonetici adina calisir. */
class KayitlarController
{
    public const KEY = 'kayitlar_baglanti';

    private function http(int $timeout): PendingRequest
    {
        abort_unless(auth()->check() && Tailscale::current(), 403);
        $c = json_decode((string) Settings::getSecret(self::KEY), true);
        abort_unless(is_array($c) && isset($c['port'], $c['key']), 503);
        if (session()->isStarted()) {
            session()->save(); // uzun istek diger sayfalari bekletmesin
        }

        return Http::baseUrl('http://127.0.0.1:'.(int) $c['port'].'/kayitlar')->withToken($c['key'])->withHeaders(['X-AGFO' => '1'])
            ->connectTimeout(5)->timeout($timeout)->withoutRedirecting();
    }

    private function hata(string $message, int $status): Response
    {
        return response(json_encode(['success' => false, 'data' => ['message' => $message]], JSON_UNESCAPED_UNICODE), $status, ['Content-Type' => 'application/json', 'Cache-Control' => 'no-store']);
    }

    public function veri(Request $request, string $islem): Response
    {
        if (in_array($islem, ['login', 'logout'], true)) {
            return $this->hata('İşlem bulunamadı.', 404);
        }
        $http = $this->http($islem === 'draft' ? 280 : 120);
        set_time_limit(300);
        try {
            $r = $http->withBody((string) $request->getContent() ?: '{}', 'application/json')->post('/api/'.$islem);
        } catch (Throwable) {
            return $this->hata('AGFO Kayıtlar yanıt vermiyor.', 502);
        }

        return response($r->body(), $r->status(), ['Content-Type' => 'application/json', 'Cache-Control' => 'no-store']);
    }

    public function dosya(Request $request): Response
    {
        $http = $this->http(90);
        try {
            $r = $http->get('/file', ['id' => (int) $request->query('id')]);
        } catch (Throwable) {
            return response('AGFO Kayıtlar yanıt vermiyor.', 502, ['Content-Type' => 'text/plain; charset=utf-8']);
        }
        if (! $r->successful()) {
            return response($r->body(), $r->status(), ['Content-Type' => 'text/plain; charset=utf-8']);
        }

        return response($r->body(), 200, ['Content-Type' => 'application/octet-stream', 'Content-Disposition' => $r->header('Content-Disposition') ?: 'attachment', 'X-Content-Type-Options' => 'nosniff', 'Cache-Control' => 'no-store']);
    }
}
