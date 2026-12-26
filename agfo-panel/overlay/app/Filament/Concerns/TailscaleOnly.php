<?php

namespace App\Filament\Concerns;

use App\Support\Tailscale;

trait TailscaleOnly
{
    public static function canAccess(): bool
    {
        return parent::canAccess() && Tailscale::current();
    }

    /** Livewire her istekte calistirir; yalniz sayfa acilisi degil, her dugme de denetlenir. */
    public function bootTailscaleOnly(): void
    {
        abort_unless(static::canAccess(), 403);
    }
}
