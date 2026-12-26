<?php

namespace App\Http\Controllers;

use App\Models\User;
use Illuminate\Http\Request;
use Illuminate\Support\Facades\Auth;
use Illuminate\Support\Facades\RateLimiter;

/**
 * Domain Center menusundeki baglantiyla sifresiz giris (/agfo/go?t=...).
 * Anahtarin kendisi yalnizca Domain Center sunucusunda durur; panel ozetini karsilastirir.
 */
class AgfoSsoController extends Controller
{
    public function __invoke(Request $request)
    {
        if ($request->query('id')) { // menuden arac acma; giris ve cihaz denetimi orada
            return redirect('/agfo/open?id='.rawurlencode((string) $request->query('id')));
        }
        $key = 'agfo-sso:'.$request->ip();
        if (RateLimiter::tooManyAttempts($key, 10)) {
            abort(429);
        }
        $hash = (string) config('agfo.sso_hash');
        $token = (string) $request->query('t', '');
        if ($hash === '' || strlen($token) < 32 || ! hash_equals($hash, hash('sha256', $token))) {
            RateLimiter::hit($key, 600);
            abort(404);
        }
        $email = (string) config('agfo.sso_email');
        $user = $email !== '' ? User::where('email', $email)->first() : User::orderBy('id')->first();
        if (! $user) {
            abort(404);
        }
        RateLimiter::clear($key);
        Auth::guard('web')->login($user);
        $request->session()->regenerate();

        return redirect('/admin')->withHeaders([
            'Cache-Control' => 'no-store',
            'Referrer-Policy' => 'no-referrer',
        ]);
    }
}
