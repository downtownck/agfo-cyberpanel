<?php

namespace App\Filament\Concerns;

use App\Filament\Pages\WpJobs;
use App\Support\WpEngine;
use Filament\Notifications\Notification;

trait StartsWpJobs
{
    /** Uzun isi baslatir ve is ekranina gider. */
    protected function startJob(string $path, array $data = []): void
    {
        try {
            $id = WpEngine::start($path, $data);
        } catch (\Throwable $e) {
            $this->fail($e);

            return;
        }
        $this->redirect(WpJobs::getUrl(['job' => $id]));
    }

    protected function fail(\Throwable $e, string $title = 'Olmadı'): void
    {
        Notification::make()->danger()->title($title)->body($e->getMessage())->persistent()->send();
    }
}
