<?php

namespace App\Filament\Pages;

use App\Filament\Concerns\BacksUpSites;
use App\Filament\Concerns\TailscaleOnly;
use App\Support\WpEngine;
use Filament\Actions\Action;
use Filament\Forms\Components\TextInput;
use Filament\Notifications\Notification;
use Filament\Pages\Page;
use Filament\Tables\Columns\TextColumn;
use Filament\Tables\Concerns\InteractsWithTable;
use Filament\Tables\Contracts\HasTable;
use Filament\Tables\Table;
use Livewire\Attributes\Locked;
use Livewire\Attributes\Url;

/** Bir sitenin yedekleri: gunluk, geri yukleme. */
class WpBackupSite extends Page implements HasTable
{
    use BacksUpSites;
    use InteractsWithTable;
    use TailscaleOnly;

    protected static bool $shouldRegisterNavigation = false;

    protected static ?string $slug = 'wordpress/yedekler/site';

    protected string $view = 'filament.pages.wp-backups';

    #[Url(as: 'sunucu')]
    #[Locked]
    public string $server = '';

    #[Url]
    #[Locked]
    public string $site = '';

    public ?string $error = null;

    public bool $busy = false;

    public function mount(): void
    {
        abort_unless(isset(WpEngine::SERVERS[$this->server]) && preg_match('/^[a-z0-9][a-z0-9.-]{2,120}$/', $this->site), 404);
    }

    public function getTitle(): string
    {
        return $this->site;
    }

    public function getSubheading(): string
    {
        return 'Yedekler · '.(WpEngine::SERVERS[$this->server] ?? '');
    }

    /** @return array<string> */
    public function getBreadcrumbs(): array
    {
        return [WpBackups::getUrl() => 'Yedekler', $this->site];
    }

    public function tick(): void
    {
        WpEngine::forget('wpb');
        $this->flushCachedTableRecords();
    }

    /** @return array<string, array<string, mixed>> */
    public function rows(): array
    {
        try {
            $list = WpEngine::siteBackupList($this->server, $this->site);
            $this->error = null;
        } catch (\Throwable $e) {
            $this->error = $e->getMessage();
            $this->busy = false;

            return [];
        }
        $rows = [];
        foreach ($list as $b) {
            $job = collect($b['jobs'])->last();
            $b['percent'] = $job['percent'] ?? null;
            $b['status'] = $job ? $job['op'].'-'.$job['status'] : ($b['ready'] ? 'ready' : 'unknown');
            $rows[$b['id']] = $b;
        }
        $this->busy = (bool) collect($rows)->first(fn (array $b): bool => str_ends_with($b['status'], '-running'));

        return $rows;
    }

    public function table(Table $table): Table
    {
        $states = [
            'backup-running' => ['Yedekleniyor', 'info'], 'backup-done' => ['Hazır', 'success'], 'backup-failed' => ['Yedek olmadı', 'danger'],
            'restore-running' => ['Geri yükleniyor', 'info'], 'restore-done' => ['Geri yüklendi', 'success'], 'restore-failed' => ['Geri yükleme olmadı', 'danger'],
            'ready' => ['Hazır', 'success'], 'unknown' => ['—', 'gray'],
        ];

        return $table
            ->records(fn (): array => $this->rows())
            ->paginated(false)
            ->emptyStateHeading('Yedek yok')
            ->columns([
                TextColumn::make('created')->label('Tarih')->weight('semibold')
                    ->state(fn (array $record): string => WpEngine::when($record['created'])
                        ?: WpEngine::local(preg_replace('/^(\d{4})(\d\d)(\d\d)-(\d\d)(\d\d).*$/', '$1-$2-$3 $4:$5', $record['id']), WpEngine::zone($this->site))),
                TextColumn::make('kind')->label('Tür')->state(fn (array $record): string => $record['kind'] === 'pre-restore' ? 'Geri yükleme öncesi' : 'Elle'),
                TextColumn::make('components')->label('İçerik')
                    ->state(fn (array $record): string => implode(', ', array_map(fn (string $c): string => self::COMPONENTS[$c] ?? $c, $record['components']))),
                TextColumn::make('size')->label('Boyut')->formatStateUsing(fn ($state): string => WpEngine::size($state)),
                TextColumn::make('status')->label('Durum')->badge()
                    ->formatStateUsing(fn (string $state, array $record): string => ($states[$state] ?? $states['unknown'])[0]
                        .(str_ends_with($state, '-running') && $record['percent'] !== null ? ' %'.$record['percent'] : ''))
                    ->color(fn (string $state): string => ($states[$state] ?? $states['unknown'])[1]),
            ])
            ->recordActions([
                Action::make('restore')->label('Geri yükle')->icon('heroicon-o-arrow-uturn-left')->color('danger')
                    ->visible(fn (array $record): bool => $record['ready'] && ! $this->busy)
                    ->modalHeading(fn (array $record): string => $this->site.' · '.WpEngine::when($record['created']))
                    ->modalDescription('Önce şimdiki hâl yedeklenir.')
                    ->modalSubmitActionLabel('Geri yükle')->modalCancelActionLabel('Vazgeç')
                    ->schema(fn (array $record): array => [
                        self::components($record['components']),
                        TextInput::make('confirm')->label('Onay için site adını yazın')->placeholder($this->site)->required()->autocomplete(false)
                            ->in([$this->site])->validationMessages(['in' => 'Site adını aynen yazın.']),
                    ])
                    ->action(function (array $record, array $data): void {
                        try {
                            WpEngine::siteRestore($this->server, $this->site, $record['id'], array_values($data['components']));
                            Notification::make()->success()->title('Geri yükleme başladı')->send();
                        } catch (\Throwable $e) {
                            Notification::make()->danger()->title('Başlamadı')->body($e->getMessage())->persistent()->send();
                        }
                        $this->busy = true;
                        $this->flushCachedTableRecords();
                    }),
                Action::make('log')->label('Günlük')->icon('heroicon-o-document-text')->color('gray')
                    ->modalHeading('Günlük')->modalSubmitAction(false)->modalCancelActionLabel('Kapat')
                    ->modalContent(fn (array $record) => view('filament.pages.wp-log', ['lines' => $this->log($record['id'])])),
            ]);
    }

    /** @return array<int, string> */
    private function log(string $id): array
    {
        try {
            $jobs = WpEngine::siteBackupJobs($this->server, $this->site, $id);
        } catch (\Throwable $e) {
            return [$e->getMessage()];
        }

        return collect($jobs)->map(fn (array $j): string => '== '.($j['op'] === 'restore' ? 'Geri yükleme' : 'Yedek')."\n".($j['log'] ?? ''))->all();
    }

    protected function getHeaderActions(): array
    {
        return [
            Action::make('backup')->label('Yedekle')->icon('heroicon-o-arrow-down-on-square')->disabled(fn (): bool => $this->busy)
                ->modalHeading(fn (): string => $this->site.' · Yedekle')->modalSubmitActionLabel('Yedekle')->modalCancelActionLabel('Vazgeç')
                ->schema([self::components()])
                ->action(fn (array $data) => $this->backup($this->server, $this->site, $data['components'])),
            Action::make('refresh')->label('Yenile')->icon('heroicon-o-arrow-path')->color('gray')->action(fn () => $this->tick()),
        ];
    }
}
