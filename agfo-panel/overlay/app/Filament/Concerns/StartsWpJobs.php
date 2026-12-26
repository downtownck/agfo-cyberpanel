<?php

namespace App\Filament\Concerns;

use App\Support\WpEngine;
use Filament\Notifications\Notification;
use Livewire\Attributes\On;

trait StartsWpJobs
{
    /** Uzun isi baslatir; ilerlemesi ayni sayfadaki cubukta (WpJobBar) gorunur. */
    protected function startJob(string $path, array $data = []): void
    {
        try {
            $id = WpEngine::start($path, $data);
        } catch (\Throwable $e) {
            $this->fail($e);

            return;
        }
        $this->dispatch('wp-job-started', id: $id);
    }

    /** Is bitti: liste ve menudeki sayi yenilenir. */
    #[On('wp-job-done')]
    public function jobDone(): void
    {
        WpEngine::forget('overview', 'recovery', 'template', 'free');
        $this->flushCachedTableRecords();
        $this->dispatch('refresh-sidebar');
    }

    protected function fail(\Throwable $e, string $title = 'Olmadı'): void
    {
        Notification::make()->danger()->title($title)->body($e->getMessage())->persistent()->send();
    }
}
