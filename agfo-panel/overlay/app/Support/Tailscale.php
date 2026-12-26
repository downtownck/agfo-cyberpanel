<?php

namespace App\Support;

use Symfony\Component\HttpFoundation\IpUtils;

/** Sunucu yonetimi ekranlari yalniz kisisel Tailscale cihazlarindan acilir. */
class Tailscale
{
    public static function allowed(?string $ip): bool
    {
        if (! $ip || ! filter_var($ip, FILTER_VALIDATE_IP)) {
            return false;
        }
        $deny = array_filter(array_map('trim', explode(',', (string) config('agfo.ts_deny'))));

        return IpUtils::checkIp($ip, ['100.64.0.0/10', 'fd7a:115c:a1e0::/48'])
            && ! ($deny && IpUtils::checkIp($ip, $deny));
    }

    public static function current(): bool
    {
        // Vekil basliklarina bakilmaz: yalniz gercek baglanti adresi.
        return self::allowed(request()->server('REMOTE_ADDR'));
    }
}
