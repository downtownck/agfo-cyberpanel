<?php

namespace App\Filament\Concerns;

use App\Support\Siir\SiirMotor;
use Filament\Notifications\Notification;
use Livewire\Attributes\Url;

/** Uzun siir islemini arka planda baslatir ve sonucu bekler. Sayfa yenilense de is surer. */
trait SiirIsi
{
    #[Url(as: 'is')]
    public ?int $jobId = null;

    public bool $busy = false;

    public int $seconds = 0;

    /** @param  array<string, mixed>  $payload */
    private function begin(string $op, array $payload): void
    {
        if ($this->busy) {
            return;
        }
        try {
            $this->jobId = SiirMotor::start($op, $payload);
            $this->busy = true;
            $this->seconds = 0;
        } catch (\Throwable $e) {
            Notification::make()->danger()->title('Başlatılamadı')->body($e->getMessage())->send();
        }
    }

    public function tick(): void
    {
        if (! $this->jobId) {
            $this->busy = false;

            return;
        }
        $job = SiirMotor::job($this->jobId, self::OP);
        $this->seconds = $job['seconds'];
        $this->busy = in_array($job['state'], ['queued', 'running'], true);
        if ($job['state'] === 'done') {
            $this->finish($job['result']);
        } elseif ($job['state'] === 'failed') {
            $this->jobId = null;
            Notification::make()->danger()->title('Tamamlanamadı')->body($job['error'])->persistent()->send();
        }
    }
}
