<?php

return [
    // Domain Center'dan sifresiz giris: anahtarin yalnizca SHA-256 ozeti burada tutulur.
    'sso_hash' => env('AGFO_SSO_HASH', ''),
    'sso_email' => env('AGFO_SSO_EMAIL', ''),
];
