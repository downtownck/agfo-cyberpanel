<?php

namespace App\Support\Siir;

/** Motor islemini yanitla bitirir (WordPress'teki wp_send_json yerine). */
final class SiirYanit extends \RuntimeException
{
    /** @param  array<string, mixed>  $data */
    public function __construct(public readonly bool $ok, public readonly array $data)
    {
        parent::__construct((string) ($data['message'] ?? ''));
    }
}
