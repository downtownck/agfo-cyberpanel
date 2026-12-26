<?php

namespace App\Filament\Pages;

use App\Filament\Concerns\StartsWpJobs;
use App\Filament\Concerns\TailscaleOnly;
use App\Support\WpEngine;
use BackedEnum;
use Filament\Actions\Action;
use Filament\Forms\Components\CheckboxList;
use Filament\Notifications\Notification;
use Filament\Pages\Page;
use Filament\Tables\Columns\TextColumn;
use Filament\Tables\Concerns\InteractsWithTable;
use Filament\Tables\Contracts\HasTable;
use Filament\Tables\Filters\Filter;
use Filament\Tables\Table;
use UnitEnum;

/** Bekleyen guncellemeler: eklenti ve temalar tek listede, tek dugmeyle. */
class WpUpdates extends Page implements HasTable
{
    use InteractsWithTable;
    use StartsWpJobs;
    use TailscaleOnly;

    protected static string | BackedEnum | null $navigationIcon = 'heroicon-o-arrow-down-tray';

    protected static string | UnitEnum | null $navigationGroup = 'WordPress';

    protected static ?string $navigationLabel = 'Güncellemeler';

    protected static ?string $title = 'Güncellemeler';

    protected static ?string $slug = 'wordpress/guncellemeler';

    protected static ?int $navigationSort = 0;

    protected string $view = 'filament.pages.wp-table';

    public ?string $error = null;

    public ?string $at = null;

    /** @return array<string, array<string, mixed>> */
    public static function pending(bool $inactive = false): array
    {
        $data = WpEngine::overview();
        $rows = $covered = [];
        $wanted = fn (array $s): bool => $inactive || ! empty($s['active']);
        foreach ($data['upstream'] ?? [] as $u) {
            foreach (array_merge($u['targets'], $u['blocked']) as $t) {
                $covered[$u['kind'].':'.$t['folder'].':'.$t['site']] = true;
            }
            $u['targets'] = array_values(array_filter($u['targets'], $wanted));
            $u['blocked'] = array_values(array_filter($u['blocked'], $wanted));
            if ($u['targets'] || $u['blocked']) {
                $rows[$u['kind'].':'.$u['slug'].':up'] = $u + ['state' => $u['targets'] ? 'ready' : 'blocked'];
            }
        }
        foreach (array_merge($data['plugins'] ?? [], $data['themes'] ?? []) as $p) {
            $sites = collect($p['sites'])->whereIn('site', $p['behind'])->filter($wanted)
                ->reject(fn (array $s): bool => isset($covered[$p['kind'].':'.$p['slug'].':'.$s['site']]))->values()->all();
            if (! $sites) {
                continue;
            }
            $state = $p['clash'] || ! $p['newest'] ? 'clash' : (! empty($p['trial']) ? 'trial' : 'ready');
            $rows[$p['kind'].':'.$p['slug']] = [
                'kind' => $p['kind'], 'slug' => $p['slug'], 'name' => $p['name'], 'newest' => $p['newest'],
                'newest_version' => $p['newest_version'], 'targets' => $sites, 'blocked' => [], 'state' => $state,
            ];
        }
        uasort($rows, fn (array $a, array $b): int => [$a['state'] !== 'ready', $a['name']] <=> [$b['state'] !== 'ready', $b['name']]);

        return $rows;
    }

    /** @return array<string, array<string, mixed>> */
    public static function ready(): array
    {
        return array_filter(self::pending(), fn (array $r): bool => $r['state'] === 'ready');
    }

    public static function getNavigationBadge(): ?string
    {
        try {
            return static::canAccess() ? ((string) count(self::ready()) ?: null) : null;
        } catch (\Throwable) {
            return null;
        }
    }

    public static function getNavigationBadgeColor(): string
    {
        return 'warning';
    }

    /** @return array<string, array<string, mixed>> */
    public function rows(?string $search, ?array $filters): array
    {
        try {
            $rows = self::pending(! empty($filters['inactive']['isActive']));
            $this->at = WpEngine::overview()['scanned_at'] ?? null;
            $this->error = null;
        } catch (\Throwable $e) {
            $this->error = $e->getMessage();

            return [];
        }
        $q = mb_strtolower(trim((string) $search));

        return $q === '' ? $rows : array_filter($rows, fn (array $r): bool => str_contains(mb_strtolower($r['name'].' '.$r['slug']), $q));
    }

    /** @return array<string, string> */
    private static function siteOptions(array $record): array
    {
        return collect($record['targets'])->mapWithKeys(fn (array $s): array => [$s['site'] => $s['site'].' · '.$s['version']])->all();
    }

    public function table(Table $table): Table
    {
        return $table
            ->records(fn (?string $search, ?array $filters): array => $this->rows($search, $filters))
            ->deferLoading()
            ->paginated(false)
            ->searchable()
            ->emptyStateIcon('heroicon-o-check-circle')
            ->emptyStateHeading('Her şey güncel')
            ->filters([
                Filter::make('inactive')->label('Kapalı olanları da göster')->toggle(),
            ])
            ->columns([
                TextColumn::make('name')->label('Ad')->weight('semibold')->wrap()
                    ->description(fn (array $record): string => $record['kind'] === 'theme' ? 'Tema' : 'Eklenti'),
                TextColumn::make('targets')->label('Site')->html()
                    ->state(fn (array $record): string => collect(self::siteOptions($record))
                        ->merge(collect($record['blocked'])->mapWithKeys(fn (array $s): array => [$s['site'] => $s['site'].' · '.$s['version'].' · '.$s['why']]))
                        ->map(fn (string $t): string => e($t))->implode('<br>')),
                TextColumn::make('newest_version')->label('Yeni sürüm')->weight('semibold'),
                TextColumn::make('state')->label('Durum')->badge()
                    ->formatStateUsing(fn (string $state): string => ['ready' => 'Hazır', 'trial' => 'Denemede', 'clash' => 'İçerik farklı', 'blocked' => 'Site eski'][$state])
                    ->color(fn (string $state): string => ['ready' => 'success', 'trial' => 'info', 'clash' => 'danger', 'blocked' => 'gray'][$state]),
            ])
            ->recordActions([
                Action::make('update')->label('Güncelle')->button()->icon('heroicon-o-arrow-down-tray')
                    ->visible(fn (array $record): bool => in_array($record['state'], ['ready', 'trial'], true))
                    ->color(fn (array $record): string => $record['state'] === 'trial' ? 'gray' : 'primary')
                    ->modalHeading(fn (array $record): string => $record['name'].' · '.$record['newest_version'])
                    ->modalSubmitActionLabel('Güncelle')->modalCancelActionLabel('Vazgeç')
                    ->schema(fn (array $record): array => [
                        CheckboxList::make('sites')->label('Siteler')->options($o = self::siteOptions($record))
                            ->default(array_keys($o))->required()->bulkToggleable(),
                    ])
                    ->action(fn (array $record, array $data) => $this->startJob('/api/update', ['items' => [[
                        'kind' => $record['kind'], 'slug' => $record['slug'], 'version' => $record['newest'], 'sites' => array_values($data['sites']),
                    ]]])),
            ]);
    }

    protected function getHeaderActions(): array
    {
        try {
            $auto = WpEngine::overview()['mesh_auto'] ?? null;
            $ready = self::ready();
        } catch (\Throwable) {
            $auto = null;
            $ready = [];
        }

        return [
            Action::make('all')->label('Tümünü güncelle')->icon('heroicon-o-arrow-down-tray')
                ->visible(count($ready) > 0)
                ->modalHeading('Tümünü güncelle')->modalSubmitActionLabel('Güncelle')->modalCancelActionLabel('Vazgeç')
                ->schema([
                    CheckboxList::make('items')->hiddenLabel()->required()->bulkToggleable()
                        ->options($o = array_map(fn (array $r): string => $r['name'].' '.$r['newest_version'].' · '.collect($r['targets'])->pluck('site')->implode(', '), $ready))
                        ->default(array_keys($o)),
                ])
                ->action(fn (array $data) => $this->startJob('/api/update', [
                    'items' => collect(self::ready())->only($data['items'])->map(fn (array $r): array => [
                        'kind' => $r['kind'], 'slug' => $r['slug'], 'version' => $r['newest'], 'sites' => collect($r['targets'])->pluck('site')->all(),
                    ])->values()->all(),
                ])),
            Action::make('scan')->label('Şimdi kontrol et')->icon('heroicon-o-arrow-path')->color('gray')
                ->action(fn () => $this->startJob('/api/scan')),
            Action::make('auto')->label('Otomatik güncelleme: '.($auto ? 'Açık' : 'Kapalı'))->visible($auto !== null)
                ->icon($auto ? 'heroicon-o-bolt' : 'heroicon-o-bolt-slash')->color($auto ? 'danger' : 'gray')
                ->requiresConfirmation()->modalDescription(null)
                ->modalHeading($auto ? 'Otomatik güncelleme kapatılsın mı?' : 'Otomatik güncelleme açılsın mı?')
                ->modalSubmitActionLabel($auto ? 'Kapat' : 'Aç')->modalCancelActionLabel('Vazgeç')
                ->action(function () use ($auto): void {
                    try {
                        $res = WpEngine::meshAuto(! $auto);
                        Notification::make()->success()->title('Otomatik güncelleme '.($res['on'] ? 'açık' : 'kapalı'))->send();
                    } catch (\Throwable $e) {
                        $this->fail($e);
                    }
                    $this->redirect(static::getUrl());
                }),
        ];
    }
}
