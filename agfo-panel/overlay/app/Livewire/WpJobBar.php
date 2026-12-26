<?php

namespace App\Livewire;

use App\Filament\Pages\WpJobs;
use App\Support\Tailscale;
use App\Support\WpEngine;
use Illuminate\Contracts\View\View;
use Livewire\Attributes\On;
use Livewire\Component;

/** Calisan isin ilerleme cubugu. Yalniz okur; is bitince sayfaya haber verir. */
class WpJobBar extends Component
{
    public string $job = '';

    public bool $running = false;

    public function boot(): void
    {
        abort_unless(auth()->check() && Tailscale::current(), 403);
    }

    /** Sayfa yenilense de suren is gorunur. */
    public function mount(): void
    {
        try {
            $live = collect(WpEngine::jobs())->firstWhere('state', 'running');
        } catch (\Throwable) {
            $live = null;
        }
        if ($live) {
            $this->start((string) $live['id']);
        }
    }

    #[On('wp-job-started')]
    public function start(string $id): void
    {
        $this->job = preg_match('/^[A-Za-z0-9-]{1,60}$/', $id) ? $id : '';
        $this->running = $this->job !== '';
    }

    public function tick(): void
    {
        if ($this->running && ! in_array($this->detail()['state'] ?? 'running', ['running'], true)) {
            $this->running = false;
            $this->dispatch('wp-job-done');
        }
    }

    public function close(): void
    {
        $this->job = '';
        $this->running = false;
    }

    /** @return array<string, mixed> */
    private function detail(): array
    {
        try {
            return $this->job === '' ? [] : WpEngine::job($this->job);
        } catch (\Throwable) {
            return []; // motor yeniden baslarken bir sonraki yoklamada gelir
        }
    }

    public function render(): View
    {
        $d = $this->detail();
        $results = collect($d['results'] ?? []);
        $total = (int) ($d['total'] ?? 0);
        $done = min($total, (int) ($d['step'] ?? $results->count()));
        $state = $this->running ? 'running' : ($d['state'] ?? '');

        return view('livewire.wp-job-bar', [
            'state' => $state,
            'label' => (WpJobs::KINDS[$d['kind'] ?? ''] ?? 'İş').' '.($d['slug'] ?? ''),
            'badge' => WpJobs::STATES[$state] ?? ['?', 'gray'],
            'now' => $d['now'] ?? '',
            'total' => $total,
            'done' => $done,
            'percent' => $state !== 'running' ? 100 : ($total ? (int) round($done / $total * 100) : 0),
            'failed' => $results->where('ok', false)->map(fn (array $r): string => $r['site'].': '
                .(($r['error'] ?? '') ?: implode('; ', $r['health']['problems'] ?? []) ?: 'Olmadı')
                .(! empty($r['rolled_back']) ? ' · eski sürüm geri kondu' : ''))->values()->all(),
            'log' => WpEngine::localLog(array_slice($d['log'] ?? [], -200), $d['started'] ?? null),
        ]);
    }
}
