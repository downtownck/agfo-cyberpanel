<?php

namespace App\Filament\Pages;

use App\Filament\Concerns\TailscaleOnly;
use App\Support\WpEngine;
use BackedEnum;
use Filament\Actions\Action;
use Filament\Notifications\Notification;
use Filament\Pages\Page;
use Livewire\Attributes\Locked;
use UnitEnum;

/** Her eklentinin ana sitesi: oneri secili gelir, liste topluca kaydedilir. */
class WpMainSites extends Page
{
    use TailscaleOnly;

    protected static string | BackedEnum | null $navigationIcon = 'heroicon-o-home-modern';

    protected static string | UnitEnum | null $navigationGroup = 'WordPress';

    protected static ?string $navigationLabel = 'Ana siteler';

    protected static ?string $title = 'Ana siteler';

    protected static ?string $slug = 'wordpress/ana-siteler';

    protected static ?int $navigationSort = 5;

    protected string $view = 'filament.pages.wp-main-sites';

    /** @var array<int, array<string, mixed>> */
    #[Locked]
    public array $rows = [];

    /** @var array<int, string> */
    #[Locked]
    public array $sites = [];

    /** @var array<int, string> satir sirasi => canli site */
    public array $main = [];

    /** @var array<int, string> satir sirasi => gelistirme sitesi ya da bos */
    public array $dev = [];

    #[Locked]
    public ?string $error = null;

    public function mount(): void
    {
        $this->load();
    }

    private function load(): void
    {
        try {
            $data = WpEngine::overview();
        } catch (\Throwable $e) {
            $this->error = $e->getMessage();

            return;
        }
        $this->error = null;
        $this->sites = array_values($data['sites'] ?? []);
        $rows = [];
        foreach ($data['plugins'] ?? [] as $p) {
            if (! $p['own'] || ! $p['sites']) {
                continue;
            }
            $rows[] = [
                'slug' => $p['slug'],
                'name' => $p['name'],
                'version' => $p['newest_version'],
                'at' => array_map(fn (array $s): array => ['site' => $s['site'], 'active' => ! empty($s['active'])], $p['sites']),
                'state' => $p['main']['saved'] ? 'saved' : ($p['main']['sure'] ? 'sure' : 'unsure'),
                'main' => $p['main']['site'],
                'dev' => $p['main']['dev'],
            ];
        }
        $order = ['unsure' => 0, 'sure' => 1, 'saved' => 2];
        usort($rows, fn (array $a, array $b): int => [count($a['at']) < 2, $order[$a['state']], mb_strtolower($a['name'])]
            <=> [count($b['at']) < 2, $order[$b['state']], mb_strtolower($b['name'])]);
        $this->rows = $rows;
        $this->main = array_column($rows, 'main');
        $this->dev = array_column($rows, 'dev');
    }

    public function save(): void
    {
        $items = [];
        foreach ($this->rows as $i => $row) {
            $site = $this->main[$i] ?? '';
            $dev = $this->dev[$i] ?? '';
            if (in_array($site, $this->sites, true)) {
                $items[$row['slug']] = ['site' => $site, 'dev' => $dev];
            }
        }
        try {
            WpEngine::saveMainSites($items);
        } catch (\Throwable $e) {
            Notification::make()->danger()->title('Kaydedilemedi')->body($e->getMessage())->persistent()->send();

            return;
        }
        foreach ($this->rows as $i => $row) {
            if (isset($items[$row['slug']])) {
                $this->rows[$i]['state'] = 'saved';
            }
        }
        Notification::make()->success()->title(count($items).' eklenti kaydedildi')->send();
    }

    protected function getHeaderActions(): array
    {
        return [
            Action::make('save')->label('Kaydet')->icon('heroicon-o-check')->action(fn () => $this->save()),
        ];
    }
}
