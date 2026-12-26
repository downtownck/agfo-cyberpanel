<?php

namespace App\Filament\Pages;

use App\Filament\Concerns\StartsWpJobs;
use App\Filament\Concerns\TailscaleOnly;
use App\Support\WpEngine;
use BackedEnum;
use Filament\Actions\Action;
use Filament\Actions\ActionGroup;
use Filament\Forms\Components\Select;
use Filament\Notifications\Notification;
use Filament\Pages\Page;
use Filament\Tables\Columns\TextColumn;
use Filament\Tables\Concerns\InteractsWithTable;
use Filament\Tables\Contracts\HasTable;
use Filament\Tables\Table;
use UnitEnum;

class WpRecovery extends Page implements HasTable
{
    use InteractsWithTable;
    use StartsWpJobs;
    use TailscaleOnly;

    protected static string | BackedEnum | null $navigationIcon = 'heroicon-o-lifebuoy';

    protected static string | UnitEnum | null $navigationGroup = 'WordPress';

    protected static ?string $navigationLabel = 'Kurtarma';

    protected static ?string $title = 'Kurtarma';

    protected static ?string $slug = 'wordpress/kurtarma';

    protected static ?int $navigationSort = 6;

    protected string $view = 'filament.pages.wp-table';

    public ?string $error = null;

    public ?string $at = null;

    /** Motor siteleri su an kontrol ediyor: ekran bitene kadar kendini yeniler. */
    public bool $busy = false;

    public function tick(): void
    {
        WpEngine::forget('recovery');
        $this->flushCachedTableRecords();
    }

    private const OPS = [
        'disable_last' => ['Son eklentiyi kapat', 'heroicon-o-backward'],
        'disable_suspects' => ['Şüphelileri kapat', 'heroicon-o-exclamation-triangle'],
        'disable_all' => ['Tüm eklentileri kapat', 'heroicon-o-no-symbol'],
        'theme_default' => ['Varsayılan temaya geç', 'heroicon-o-swatch'],
    ];

    /** @return array{string, string} */
    private static function state(array $r): array
    {
        return match (true) {
            ! ($r['http'] ?? 0) || $r['http'] >= 500 || ($r['fatal_page'] ?? false) => ['Açılmıyor', 'danger'],
            ! empty($r['mode']) => ['Kurtarma modu', 'warning'],
            ($r['fatals24'] ?? 0) > 0 => [$r['fatals24'].' hata (24 sa)', 'warning'],
            default => ['Sağlam', 'success'],
        };
    }

    /** @return array<string, array<string, mixed>> */
    public function rows(?string $search = null): array
    {
        try {
            $data = WpEngine::recovery();
            $this->busy = (bool) ($data['busy'] ?? false);
            $this->at = $data['at'] ?? null;
            $this->error = implode(' · ', array_map(fn ($k, $v) => $k.': '.$v, array_keys($data['errors'] ?? []), $data['errors'] ?? [])) ?: null;
        } catch (\Throwable $e) {
            $this->error = $e->getMessage();
            $this->busy = false;

            return [];
        }
        $rows = [];
        foreach ($data['rows'] ?? [] as $r) {
            if (! $search || str_contains($r['domain'], mb_strtolower($search))) {
                [$r['state'], $r['color']] = self::state($r);
                $rows[$r['server'].'|'.$r['domain']] = $r;
            }
        }

        return $rows;
    }

    private function run(array $record, string $op, string $plugin = ''): void
    {
        try {
            $res = WpEngine::recoveryDo($record['server'], $record['domain'], $op, $plugin);
            Notification::make()->success()->title($record['domain'].' · HTTP '.($res['http'] ?? '?'))
                ->body(implode(', ', $res['done'] ?? []))->send();
        } catch (\Throwable $e) {
            Notification::make()->danger()->title($record['domain'])->body($e->getMessage())->persistent()->send();
        }
        WpEngine::forget('recovery', 'rec:'.$record['domain']);
        $this->flushCachedTableRecords();
    }

    /** @return array<string, string> */
    private function plugins(array $record, string $which): array
    {
        try {
            $list = WpEngine::recoveryStatus($record['server'], $record['domain'])[$which] ?? [];
        } catch (\Throwable $e) {
            Notification::make()->danger()->title('Eklentiler okunamadı')->body($e->getMessage())->persistent()->send();

            return [];
        }

        return collect($list)->mapWithKeys(fn (string $p) => [$p => explode('/', $p)[0]])->sort()->all();
    }

    /** @return array<int, string> */
    private function errorLines(array $record): array
    {
        try {
            $st = WpEngine::recoveryStatus($record['server'], $record['domain']);
        } catch (\Throwable $e) {
            return [$e->getMessage()];
        }

        $d = $st['decision'] ?? [];
        $suspects = collect([$d['best'] ?? null, ...($d['candidates'] ?? [])])->filter()
            ->map(fn (array $c): string => ($c['label'] ?? $c['id'] ?? '?').' · '.($c['score'] ?? ''))->unique()->all();
        $top = array_filter([
            'Tema' => $st['theme'] ?? '',
            'Kurtarma modu' => trim(($st['mode']['type'] ?? '').' '.($st['mode']['plugin'] ?? '')),
            'Son hata' => ($d['error']['message'] ?? '') ? $d['error']['message'].' · '.($d['error']['file'] ?? '').':'.($d['error']['line'] ?? '') : '',
            'Şüpheliler' => implode(', ', $suspects),
            'Son etkinleştirilen' => $st['last_plugin']['plugin'] ?? '',
        ]);

        return array_merge(array_map(fn (string $k, string $v): string => $k.': '.$v, array_keys($top), $top), $st['debug'] ?? [], $st['log'] ?? []);
    }

    public function table(Table $table): Table
    {
        $ops = [];
        foreach (self::OPS as $op => [$label, $icon]) {
            $ops[] = Action::make($op)->label($label)->icon($icon)->color('danger')
                ->requiresConfirmation()->modalDescription(null)
                ->modalHeading(fn (array $record): string => $record['domain'].' · '.$label)
                ->action(fn (array $record) => $this->run($record, $op));
        }

        return $table
            ->records(fn (?string $search): array => $this->rows($search))
            ->paginated(false)
            ->searchable()
            ->emptyStateHeading('Site yok')
            ->columns([
                TextColumn::make('domain')->label('Site')->weight('semibold'),
                TextColumn::make('server_label')->label('Sunucu'),
                TextColumn::make('state')->label('Durum')->badge()->color(fn (array $record): string => $record['color']),
                TextColumn::make('last_fatal')->label('Son hata')->limit(110)->wrap()->placeholder('—')
                    ->tooltip(fn (array $record): ?string => ($record['last_fatal'] ?? '') ?: null),
            ])
            ->recordActions([
                Action::make('restore_all')->label('Eklentileri geri aç')->icon('heroicon-o-arrow-uturn-left')
                    // Eski bir yedek bilerek kapatilan eklentileri acabilir: yalniz kurtarma modunda gorunur.
                    ->visible(fn (array $record): bool => ! empty($record['backup']) && ! empty($record['mode']))
                    ->requiresConfirmation()->modalDescription(null)
                    ->action(fn (array $record) => $this->run($record, 'restore_all')),
                Action::make('log')->label('Hata kaydı')->icon('heroicon-o-document-text')->color('gray')
                    ->modalHeading(fn (array $record): string => $record['domain'].' · Hata kaydı')
                    ->modalContent(fn (array $record) => view('filament.pages.wp-log', ['lines' => $this->errorLines($record)]))
                    ->modalSubmitAction(false)->modalCancelActionLabel('Kapat'),
                ActionGroup::make([
                    Action::make('mesh')->label('Mesh kur')->icon('heroicon-o-share')
                        ->visible(fn (array $record): bool => ! ($record['failsafe'] ?? true))
                        ->requiresConfirmation()->modalDescription(null)
                        ->modalHeading(fn (array $record): string => $record['domain'].' · Mesh kurulsun mu?')
                        ->modalSubmitActionLabel('Kur')->modalCancelActionLabel('Vazgeç')
                        ->action(fn (array $record) => $this->startJob('/api/mesh/install', ['site' => $record['domain'], 'server' => $record['server']])),
                    Action::make('deactivate')->label('Eklenti kapat')->icon('heroicon-o-puzzle-piece')
                        ->modalHeading(fn (array $record): string => $record['domain'].' · Eklenti kapat')
                        ->modalSubmitActionLabel('Kapat')->modalCancelActionLabel('Vazgeç')
                        ->schema(fn (array $record): array => [
                            Select::make('plugin')->label('Eklenti')->required()->searchable()->optionsLimit(1000)
                                ->options($this->plugins($record, 'active')),
                        ])
                        ->action(fn (array $record, array $data) => $this->run($record, 'deactivate', (string) $data['plugin'])),
                    Action::make('activate')->label('Eklenti aç')->icon('heroicon-o-play')
                        ->modalHeading(fn (array $record): string => $record['domain'].' · Eklenti aç')
                        ->modalSubmitActionLabel('Aç')->modalCancelActionLabel('Vazgeç')
                        ->schema(fn (array $record): array => [
                            Select::make('plugin')->label('Eklenti')->required()->searchable()->optionsLimit(1000)
                                ->options($this->plugins($record, 'inactive')),
                        ])
                        ->action(fn (array $record, array $data) => $this->run($record, 'activate', (string) $data['plugin'])),
                    ...$ops,
                    Action::make('clear_mode')->label('Kurtarma modunu temizle')->icon('heroicon-o-check')
                        ->visible(fn (array $record): bool => ! empty($record['mode']))
                        ->action(fn (array $record) => $this->run($record, 'clear_mode')),
                ]),
            ]);
    }

    protected function getHeaderActions(): array
    {
        return [
            Action::make('refresh')->label('Yenile')->icon('heroicon-o-arrow-path')->color('gray')
                ->action(function (): void {
                    try {
                        WpEngine::recovery(true);
                    } catch (\Throwable $e) {
                        Notification::make()->danger()->title('Kontrol başlatılamadı')->body($e->getMessage())->send();
                    }
                    $this->flushCachedTableRecords();
                }),
        ];
    }
}
