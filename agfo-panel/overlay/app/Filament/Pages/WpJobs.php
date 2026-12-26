<?php

namespace App\Filament\Pages;

use App\Filament\Concerns\TailscaleOnly;
use App\Support\WpEngine;
use BackedEnum;
use Filament\Pages\Page;
use Livewire\Attributes\Url;
use UnitEnum;

class WpJobs extends Page
{
    use TailscaleOnly;

    protected static string | BackedEnum | null $navigationIcon = 'heroicon-o-clipboard-document-list';

    protected static string | UnitEnum | null $navigationGroup = 'WordPress';

    protected static ?string $navigationLabel = 'İşler';

    protected static ?string $title = 'İşler';

    protected static ?string $slug = 'wordpress/isler';

    protected static ?int $navigationSort = 9;

    protected string $view = 'filament.pages.wp-jobs';

    #[Url]
    public string $job = '';

    public const STATES = [
        'running' => ['Çalışıyor', 'info'],
        'done' => ['Bitti', 'success'],
        'partial' => ['Kısmen bitti', 'warning'],
        'failed' => ['Olmadı', 'danger'],
    ];

    public const KINDS = [
        'deploy' => 'Güncelleme', 'update' => 'Güncelleme', 'bulk-deploy' => 'Toplu güncelleme', 'remove' => 'Kaldırma', 'bulk-remove' => 'Toplu kaldırma',
        'scan' => 'Tarama', 'template' => 'Şablon', 'mesh' => 'Mesh',
    ];

    public function open(string $id): void
    {
        $this->job = preg_match('/^[A-Za-z0-9-]{1,60}$/', $id) ? $id : '';
    }

    /** @return array<string, mixed> */
    protected function getViewData(): array
    {
        $jobs = [];
        $detail = null;
        $error = null;
        try {
            $jobs = WpEngine::jobs();
            if ($this->job !== '') {
                $this->open($this->job);
                $detail = WpEngine::job($this->job);
                if (($detail['state'] ?? '') !== 'running') {
                    WpEngine::forget('overview');
                }
            }
        } catch (\Throwable $e) {
            $error = $e->getMessage();
        }

        return compact('jobs', 'detail', 'error');
    }
}
