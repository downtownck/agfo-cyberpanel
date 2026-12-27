<?php

return [
    // Domain Center'dan sifresiz giris: anahtarin yalnizca SHA-256 ozeti burada tutulur.
    'sso_hash' => env('AGFO_SSO_HASH', ''),
    'sso_email' => env('AGFO_SSO_EMAIL', ''),
    // WP Control Center motoru (ayni sunucuda, yalniz yerel).
    'wpcc_url' => env('AGFO_WPCC_URL', 'http://127.0.0.1:18829'),
    // WordPress kurulum sihirbazi Domain Center'dadir.
    'dc_url' => env('AGFO_DC_URL', 'https://agfo.net.tr'),
    // Tailscale'de olsa da kabul edilmeyen adresler (sunucularin kendileri), virgulle.
    'ts_deny' => env('AGFO_TS_DENY', ''),
    // Hazir ekranlar, virgulle; bos ise her sey acik (App\Support\Ready).
    'ready' => env('AGFO_READY', ''),
    // Mail bu sunucuda AGFO Motor ile yonetiliyorsa 1 (Domain Center'in mail ekrani yerine /admin/mail).
    'mail_local' => (bool) env('AGFO_MAIL_LOCAL', false),
];
