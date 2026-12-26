<?php

namespace App\Filament\Pages;

use App\Filament\Concerns\StartsWpJobs;
use App\Filament\Concerns\TailscaleOnly;
use App\Support\WpEngine;
use App\Support\WpUpdates;
use Filament\Actions\Action;
use Filament\Actions\ActionGroup;
use Filament\Actions\BulkAction;
use Filament\Forms\Components\Checkbox;
use Filament\Forms\Components\CheckboxList;
use Filament\Forms\Components\FileUpload;
use Filament\Forms\Components\Select;
use Filament\Forms\Components\Toggle;
use Filament\Notifications\Notification;
use Filament\Pages\Page;
use Filament\Schemas\Components\Utilities\Get;
use Filament\Schemas\Components\Utilities\Set;
use Filament\Tables\Columns\TextColumn;
use Filament\Tables\Concerns\InteractsWithTable;
use Filament\Tables\Contracts\HasTable;
use Filament\Tables\Enums\FiltersLayout;
use Filament\Tables\Filters\SelectFilter;
use Filament\Tables\Table;
use Illuminate\Pagination\LengthAwarePaginator;
use Illuminate\Support\Collection;
use Livewire\Attributes\Url;
use UnitEnum;

/**
 * Eklentilerin (ve ayri sayfada temalarin) tek ekrani: guncelleme, dagitma, kaldirma, eski surum,
 * ana site, arsiv ve ZIP yukleme. Satirda tek "Yonet" penceresi acilir; satir basina cok dugme sayfayi yavaslatir.
 */
abstract class WpItems extends Page implements HasTable
{
    use InteractsWithTable;
    use StartsWpJobs;
    use TailscaleOnly;

    protected static string | UnitEnum | null $navigationGroup = 'WordPress';

    protected string $view = 'filament.pages.wp-items';

    public ?string $error = null;

    public ?string $at = null;

    #[Url(as: 'liste')]
    public string $tab = '';

    /** @var array<string, array<string, mixed>>|null */
    private ?array $items = null;

    abstract public static function kind(): string;

    /** @return array<string, string> */
    abstract public static function tabs(): array;

    abstract protected static function noun(): string;

    public function mount(): void
    {
        if (! isset(static::tabs()[$this->tab])) {
            $this->tab = $this->counts()['updates'] ? 'updates' : 'all';
        }
    }

    public function openTab(string $tab): void
    {
        if (isset(static::tabs()[$tab])) {
            $this->tab = $tab;
            $this->deselectAllTableRecords();
            $this->resetPage();
            $this->flushCachedTableRecords();
        }
    }

    public static function getNavigationBadge(): ?string
    {
        try {
            return static::canAccess() ? ((string) count(WpUpdates::ready(static::kind())) ?: null) : null;
        } catch (\Throwable) {
            return null;
        }
    }

    public static function getNavigationBadgeColor(): string
    {
        return 'warning';
    }

    // ------------------------------------------------------------------ veri

    /** @return array<string, array<string, mixed>> klasor adi => oge */
    protected function items(): array
    {
        if ($this->items !== null) {
            return $this->items;
        }
        try {
            $this->items = WpUpdates::items(static::kind());
            $this->at = WpEngine::overview()['scanned_at'] ?? null;
            $this->error = null;
        } catch (\Throwable $e) {
            $this->error = $e->getMessage();
            $this->items = [];
        }

        return $this->items;
    }

    public function flushItems(): void
    {
        $this->items = null;
        $this->flushCachedTableRecords();
    }

    /** @return array<string, int> */
    public function counts(): array
    {
        $items = collect($this->items());

        return [
            'updates' => $items->filter(fn (array $r): bool => WpUpdates::sites($r, true) !== [])->count(),
            'all' => $items->reject(fn (array $r): bool => $r['archived'])->count(),
            'clash' => $items->filter(fn (array $r): bool => $r['clash'] && ! $r['archived'])->count(),
            'archive' => $items->filter(fn (array $r): bool => $r['archived'])->count(),
        ];
    }

    /** @return array<string, string> */
    protected function siteNames(): array
    {
        try {
            $sites = WpEngine::overview()['sites'] ?? [];
        } catch (\Throwable) {
            return [];
        }

        return array_combine($sites, $sites);
    }

    protected function site(): ?string
    {
        $site = $this->tableFilters['site']['value'] ?? null;

        return is_string($site) && isset($this->siteNames()[$site]) ? $site : null;
    }

    /** @return array<string, array<string, mixed>> */
    public function rows(?string $search): array
    {
        $site = $this->site();
        $active = $this->tableFilters['active']['value'] ?? null;
        $owner = $this->tableFilters['owner']['value'] ?? null;
        $q = mb_strtolower(trim((string) $search));
        $rows = [];
        foreach ($this->items() as $slug => $r) {
            $here = $site ? collect($r['sites'])->firstWhere('site', $site) : null;
            if (($site && ! $here) || ($owner === 'own' && ! $r['own']) || ($owner === 'other' && $r['own'])
                || ($q !== '' && ! str_contains(mb_strtolower($slug.' '.$r['name']), $q))) {
                continue;
            }
            if ($this->tab === 'updates') {
                $old = array_filter(WpUpdates::sites($r, $active !== 'off'), fn (array $s): bool => ! $site || $s['site'] === $site);
                if (! $old || ($active === 'off' && ! array_filter($old, fn (array $s): bool => empty($s['active'])))) {
                    continue;
                }
                $r['old'] = $active === 'off' ? array_filter($old, fn (array $s): bool => empty($s['active'])) : $old;
            } else {
                if (($this->tab === 'archive') !== (bool) $r['archived'] || ($this->tab === 'clash' && ! $r['clash'])) {
                    continue;
                }
                $on = $here ? ! empty($here['active']) : (bool) array_filter($r['sites'], fn (array $s): bool => ! empty($s['active']));
                if (($active === 'on' && ! $on) || ($active === 'off' && $on)) {
                    continue;
                }
            }
            $r['here'] = $here;
            $r['status'] = WpUpdates::status($r);
            $rows[$slug] = $r;
        }

        return $rows;
    }

    // ------------------------------------------------------------------ liste

    public function table(Table $table): Table
    {
        return $table
            ->records(function (?string $search, int | string $page, int | string $recordsPerPage): LengthAwarePaginator {
                $rows = $this->rows($search);
                $per = $recordsPerPage === 'all' ? max(1, count($rows)) : (int) $recordsPerPage;

                return new LengthAwarePaginator(array_slice($rows, ((int) $page - 1) * $per, $per, true), count($rows), $per, (int) $page);
            })
            ->resolveSelectedRecordsUsing(fn (array $keys): Collection => collect($this->rows(null))->only($keys))
            ->paginated([25, 50, 100, 'all'])->defaultPaginationPageOption(25)
            ->searchable()
            ->emptyStateIcon('heroicon-o-check-circle')
            ->emptyStateHeading(fn (): string => $this->tab === 'updates' ? 'Her şey güncel' : 'Kayıt yok')
            ->deferFilters(false)
            ->filtersLayout(FiltersLayout::AboveContent)
            ->filtersFormColumns(['default' => 1, 'sm' => 3])
            ->filters([
                SelectFilter::make('site')->label('Site')->options(fn (): array => $this->siteNames())->searchable()->placeholder('Bütün siteler'),
                SelectFilter::make('active')->label('Durum')->options(['on' => 'Etkin', 'off' => 'Kapalı'])->placeholder('Hepsi'),
                SelectFilter::make('owner')->label('Kimin')->options(['own' => 'Bizim', 'other' => 'Diğer'])->placeholder('Hepsi'),
            ])
            ->columns([
                TextColumn::make('name')->label(static::noun())->weight('semibold')->wrap()
                    ->description(fn (array $record): string => $record['slug'].' · '.($record['own'] ? 'Bizim' : 'Diğer')),
                TextColumn::make('where')->label('Site')->html()->state(fn (array $record): string => self::where($record)),
                TextColumn::make('newest_version')->label('En yeni')->placeholder('—')
                    ->state(fn (array $record): ?string => $record['updates'][0]['newest_version'] ?? $record['newest_version']),
                TextColumn::make('status')->label('Durum')->badge()
                    ->formatStateUsing(fn (string $state): string => WpUpdates::STATUS[$state][0])
                    ->color(fn (string $state): string => WpUpdates::STATUS[$state][1]),
            ])
            ->recordAction('manage')
            ->recordActions([
                Action::make('update')->label('Güncelle')->button()->icon('heroicon-o-arrow-down-tray')
                    ->visible(fn (array $record): bool => in_array($record['status'], ['ready', 'trial'], true))
                    ->color(fn (array $record): string => $record['status'] === 'trial' ? 'gray' : 'primary')
                    ->modalHeading(fn (array $record): string => $record['name'])
                    ->modalSubmitActionLabel('Güncelle')->modalCancelActionLabel('Vazgeç')
                    ->schema(fn (array $record): array => $this->updateForm($record))
                    ->action(fn (array $record, array $data) => $this->update($record, $data['sites'])),
                $this->manageAction(),
            ])
            ->toolbarActions($this->bulkActions());
    }

    private static function where(array $r): string
    {
        $line = fn (array $s): string => e($s['site'].' · '.$s['version'].(($s['why'] ?? '') ? ' · '.$s['why'] : ''));
        if (isset($r['old'])) {
            return implode('<br>', array_map($line, $r['old']));
        }
        if ($r['here']) {
            return e($r['here']['version'].' · '.(! empty($r['here']['active']) ? 'Etkin' : 'Kapalı'));
        }

        return $r['sites'] ? count($r['sites']).' site' : '—';
    }

    // ------------------------------------------------------------------ guncelle

    /** @return array<string, string> "sira|site" => etiket */
    private function updateOptions(array $r, bool $activeOnly = false): array
    {
        $out = [];
        foreach ($r['updates'] as $i => $u) {
            foreach (in_array($u['state'], ['ready', 'trial'], true) ? $u['targets'] : [] as $s) {
                if ((! $activeOnly || ! empty($s['active'])) && (! $this->site() || $this->site() === $s['site'])) {
                    $out[$i.'|'.$s['site']] = $s['site'].' · '.$s['version'].' → '.$u['newest_version'].(empty($s['active']) ? ' · kapalı' : '');
                }
            }
        }

        return $out;
    }

    /** @return array<int, mixed> */
    private function updateForm(array $r): array
    {
        $active = array_keys($this->updateOptions($r, true));

        return [
            CheckboxList::make('sites')->label('Siteler')->options($all = $this->updateOptions($r))
                ->default($active ?: array_keys($all))->required()->bulkToggleable(),
        ];
    }

    /** @param array<int, string> $picked @return array<int, array<string, mixed>> */
    private function updateItems(array $r, array $picked): array
    {
        $by = [];
        foreach (array_intersect($picked, array_keys($this->updateOptions($r))) as $key) {
            [$i, $site] = explode('|', $key, 2);
            $by[$i][] = $site;
        }

        return array_values(array_map(fn (int $i, array $sites): array => [
            'kind' => static::kind(), 'slug' => $r['updates'][$i]['slug'], 'version' => $r['updates'][$i]['newest'], 'sites' => $sites,
        ], array_keys($by), $by));
    }

    private function update(array $r, array $picked): void
    {
        $this->startJob('/api/update', ['items' => $this->updateItems($r, $picked)]);
    }

    // ------------------------------------------------------------------ yonet

    private function manageAction(): Action
    {
        $rec = fn (array $mountedActions): array => $mountedActions[0]->getRecord();

        return Action::make('manage')->label('Yönet')->icon('heroicon-o-cog-6-tooth')->color('gray')
            ->slideOver()
            ->modalHeading(fn (array $record): string => $record['name'])
            ->modalContent(fn (array $record) => view('filament.pages.wp-item', ['record' => $record, 'theme' => static::kind() === 'theme']))
            ->modalSubmitAction(false)->modalCancelActionLabel('Kapat')
            ->extraModalFooterActions([
                Action::make('mUpdate')->label('Güncelle')->icon('heroicon-o-arrow-down-tray')->cancelParentActions()
                    ->visible(fn (array $mountedActions): bool => in_array($rec($mountedActions)['status'], ['ready', 'trial', 'idle'], true))
                    ->modalHeading(fn (array $mountedActions): string => $rec($mountedActions)['name'])
                    ->modalSubmitActionLabel('Güncelle')->modalCancelActionLabel('Vazgeç')
                    ->schema(fn (array $mountedActions): array => $this->updateForm($rec($mountedActions)))
                    ->action(fn (array $mountedActions, array $data) => $this->update($rec($mountedActions), $data['sites'])),
                Action::make('mDeploy')->label('Sürüm dağıt')->icon('heroicon-o-arrow-up-tray')->color('gray')->cancelParentActions()
                    ->visible(fn (array $mountedActions): bool => (bool) $rec($mountedActions)['sites'] && $rec($mountedActions)['versions'])
                    ->modalHeading(fn (array $mountedActions): string => $rec($mountedActions)['name'].' · Dağıt')
                    ->modalSubmitActionLabel('Dağıt')->modalCancelActionLabel('Vazgeç')
                    ->schema(fn (array $mountedActions): array => $this->deployForm(static::kind(), $rec($mountedActions)['slug'], $rec($mountedActions)['versions']))
                    ->action(fn (array $mountedActions, array $data) => $this->deploy(static::kind(), $rec($mountedActions)['slug'], $data)),
                Action::make('mRollback')->label('Eski sürüme dön')->icon('heroicon-o-arrow-uturn-left')->color('gray')->cancelParentActions()
                    ->visible(fn (array $mountedActions): bool => (bool) $rec($mountedActions)['sites'])
                    ->modalHeading(fn (array $mountedActions): string => $rec($mountedActions)['name'].' · Eski sürüm')
                    ->modalSubmitActionLabel('Geri dön')->modalCancelActionLabel('Vazgeç')
                    ->schema(function (array $mountedActions) use ($rec): array {
                        $r = $rec($mountedActions);
                        $sites = collect($r['sites'])->mapWithKeys(fn (array $s): array => [$s['site'] => $s['site'].' · '.$s['version']])->all();

                        return [
                            Select::make('site')->label('Site')->options($sites)->default($this->site() ?? (count($sites) === 1 ? array_key_first($sites) : null))
                                ->required()->live()->afterStateUpdated(fn (Set $set) => $set('backup', null)),
                            Select::make('backup')->label('Yedek')->required()
                                ->options(fn (Get $get): array => $this->backupOptions((string) $get('site'), $r['slug'])),
                        ];
                    })
                    ->action(fn (array $mountedActions, array $data) => $this->restore($data['site'], $rec($mountedActions)['slug'], $data['backup'])),
                Action::make('mMain')->label('Ana site')->icon('heroicon-o-home-modern')->color('gray')->cancelParentActions()
                    ->visible(fn (array $mountedActions): bool => ! empty($rec($mountedActions)['main']) && $rec($mountedActions)['own'] && $rec($mountedActions)['sites'])
                    ->modalHeading(fn (array $mountedActions): string => $rec($mountedActions)['name'].' · Ana site')
                    ->modalSubmitActionLabel('Kaydet')->modalCancelActionLabel('Vazgeç')
                    ->schema(fn (array $mountedActions): array => [
                        Select::make('dev')->label('Geliştirme')->options($this->siteNames())->placeholder('Yok')->default($rec($mountedActions)['main']['dev'] ?? null),
                        Select::make('site')->label('Canlı')->options($this->siteNames())->required()->default($rec($mountedActions)['main']['site'] ?? null),
                    ])
                    ->action(function (array $mountedActions, array $data) use ($rec): void {
                        try {
                            WpEngine::saveMainSites([$rec($mountedActions)['slug'] => ['site' => $data['site'], 'dev' => (string) ($data['dev'] ?? '')]]);
                            Notification::make()->success()->title('Kaydedildi')->send();
                        } catch (\Throwable $e) {
                            $this->fail($e);
                        }
                        $this->flushItems();
                    }),
                Action::make('mArchive')->icon('heroicon-o-archive-box')->color('gray')->cancelParentActions()
                    ->label(fn (array $mountedActions): string => $rec($mountedActions)['archived_manual'] ? 'Arşivden çıkar' : 'Arşivle')
                    ->visible(fn (array $mountedActions): bool => $rec($mountedActions)['archived_manual'] || ! $rec($mountedActions)['archived'])
                    ->action(fn (array $mountedActions) => $this->archive([$rec($mountedActions)['slug']], ! $rec($mountedActions)['archived_manual'])),
                Action::make('mRemove')->label('Kaldır')->icon('heroicon-o-trash')->color('danger')->cancelParentActions()
                    ->visible(fn (array $mountedActions): bool => (bool) $rec($mountedActions)['sites'])
                    ->modalHeading(fn (array $mountedActions): string => $rec($mountedActions)['name'].' · Kaldır')
                    ->modalSubmitActionLabel('Kaldır')->modalCancelActionLabel('Vazgeç')
                    ->schema(fn (array $mountedActions): array => [
                        CheckboxList::make('sites')->label('Siteler')->required()->bulkToggleable()
                            ->options(collect($rec($mountedActions)['sites'])->mapWithKeys(fn (array $s): array => [
                                $s['site'] => $s['site'].' · '.$s['version'].(empty($s['active']) ? ' · kapalı' : ' · etkin'),
                            ])->all())
                            ->default($this->site() ? [$this->site()] : []),
                        Toggle::make('backup')->label('Yedek al')->default(true),
                        Checkbox::make('sure')->label('Onaylıyorum')->accepted()->validationMessages(['accepted' => 'Onay gerekli.']),
                    ])
                    ->action(fn (array $mountedActions, array $data) => $this->startJob('/api/remove', [
                        'kind' => static::kind(), 'slug' => $rec($mountedActions)['slug'], 'sites' => array_values($data['sites']), 'backup' => (bool) $data['backup'],
                    ])),
            ]);
    }

    // ------------------------------------------------------------------ surum dagit

    /** @return array{0: array<string, string>, 1: array<int, string>, 2: string} secenekler, secilebilenler, hata */
    private function planOptions(string $kind, string $slug, string $version): array
    {
        try {
            $plan = WpEngine::plan($kind, $slug, $version);
        } catch (\Throwable $e) {
            return [[], [], $e->getMessage()];
        }
        $options = [];
        foreach ($plan['targets'] as $t) {
            $options[$t['site']] = $t['site'].' · '.$t['from'].' → '.$plan['version_label'].(! empty($t['active']) ? ' · etkin tema' : '');
        }
        $ok = array_keys($options);
        foreach ($plan['skipped'] as $s) {
            $options[$s['site']] = $s['site'].' · '.$s['reason'];
        }

        return [$options, $ok, $options ? '' : 'Kurulu olduğu site yok.'];
    }

    /** @param array<int, string> $versions @return array<int, mixed> */
    private function deployForm(string $kind, string $slug, array $versions, ?string $first = null): array
    {
        $first ??= $versions[0] ?? '';

        return [
            Select::make('version')->label('Sürüm')->options(array_combine($versions, $versions))->default($first)->required()->live()
                ->afterStateUpdated(fn (Set $set, ?string $state) => $set('sites', $this->planOptions($kind, $slug, (string) $state)[1])),
            CheckboxList::make('sites')->label('Siteler')->required()->bulkToggleable()
                ->options(fn (Get $get): array => $this->planOptions($kind, $slug, (string) $get('version'))[0])
                ->disableOptionWhen(fn (string $value, Get $get): bool => ! in_array($value, $this->planOptions($kind, $slug, (string) $get('version'))[1], true))
                ->helperText(fn (Get $get): ?string => $this->planOptions($kind, $slug, (string) $get('version'))[2] ?: null)
                ->default($this->planOptions($kind, $slug, $first)[1]),
            Toggle::make('backup')->label('Yedek al')->default(true),
        ];
    }

    private function deploy(string $kind, string $slug, array $data): void
    {
        $this->startJob('/api/deploy', ['kind' => $kind, 'slug' => $slug, 'version' => $data['version'],
            'sites' => array_values($data['sites']), 'backup' => (bool) $data['backup']]);
    }

    /** Yuklenen ZIP'ten sonra acilir. */
    public function zipDeployAction(): Action
    {
        return Action::make('zipDeploy')
            ->modalHeading(fn (array $arguments): string => ($arguments['name'] ?? '').' · Dağıt')
            ->modalSubmitActionLabel('Dağıt')->modalCancelActionLabel('Sonra')
            ->schema(fn (array $arguments): array => $this->deployForm(
                ($arguments['kind'] ?? '') === 'theme' ? 'theme' : 'plugin', (string) ($arguments['slug'] ?? ''), [(string) ($arguments['version'] ?? '')],
            ))
            ->action(fn (array $arguments, array $data) => $this->deploy($arguments['kind'] === 'theme' ? 'theme' : 'plugin', (string) $arguments['slug'], $data));
    }

    // ------------------------------------------------------------------ yedek, arsiv

    /** "20261226130501-1.2.0-removed.tar.gz" -> "26.12.2026 13:05 · 1.2.0" */
    public static function backupLabel(string $file, string $site): string
    {
        if (! preg_match('/^(\d{4})(\d\d)(\d\d)(\d\d)(\d\d)\d\d-(.+?)(-removed)?\.tar\.gz$/', $file, $m)) {
            return $file;
        }

        return WpEngine::local("$m[1]-$m[2]-$m[3] $m[4]:$m[5]", WpEngine::zone($site))." · $m[6]";
    }

    /** @return array<string, string> */
    private function backupOptions(string $site, string $slug): array
    {
        if ($site === '') {
            return [];
        }
        try {
            $list = WpEngine::backups($site, $slug, static::kind())['backups'];
        } catch (\Throwable $e) {
            $this->fail($e, 'Yedekler okunamadı');

            return [];
        }

        return collect($list)->mapWithKeys(fn (string $f): array => [$f => self::backupLabel($f, $site)])->all();
    }

    /** @return array<string, string> */
    private function removedOptions(string $site): array
    {
        if ($site === '') {
            return [];
        }
        try {
            $list = WpEngine::backups($site, '', static::kind())['removed'];
        } catch (\Throwable $e) {
            $this->fail($e, 'Yedekler okunamadı');

            return [];
        }

        return collect($list)->mapWithKeys(fn (array $r): array => [$r['slug'].'|'.$r['backup'] => $r['slug'].' · '.self::backupLabel($r['backup'], $site)])->all();
    }

    private function restore(string $site, string $slug, string $backup): void
    {
        try {
            $res = WpEngine::rollback($site, $slug, $backup, static::kind());
            Notification::make()->success()->title($slug.' '.($res['version'] ?? '').' yüklendi')->send();
        } catch (\Throwable $e) {
            $this->fail($e);
        }
        $this->flushItems();
    }

    /** @param array<int, string> $slugs */
    private function archive(array $slugs, bool $on): void
    {
        try {
            $n = WpEngine::archive(static::kind(), $slugs, $on);
            Notification::make()->success()->title($n.($on ? ' kayıt arşivlendi' : ' kayıt arşivden çıkarıldı'))->send();
        } catch (\Throwable $e) {
            $this->fail($e);
        }
        $this->flushItems();
    }

    // ------------------------------------------------------------------ toplu

    /** @return array<int, BulkAction> */
    private function bulkActions(): array
    {
        return [
            BulkAction::make('bulkUpdate')->label('Seçilenleri güncelle')->icon('heroicon-o-arrow-down-tray')
                ->requiresConfirmation()->modalDescription(null)->deselectRecordsAfterCompletion()
                ->visible(fn (): bool => $this->tab !== 'archive')
                ->modalHeading(fn (Collection $records): string => $records->count().' kayıt güncellensin mi?')
                ->modalSubmitActionLabel('Güncelle')->modalCancelActionLabel('Vazgeç')
                ->action(function (Collection $records): void {
                    $items = $records->flatMap(fn (array $r): array => $this->updateItems($r, array_keys($this->updateOptions($r, true))))->values()->all();
                    if (! $items) {
                        Notification::make()->warning()->title('Seçilenlerde güncelleme yok')->send();

                        return;
                    }
                    $this->startJob('/api/update', ['items' => $items]);
                }),
            BulkAction::make('bulkRemove')->label('Seçilenleri kaldır')->icon('heroicon-o-trash')->color('danger')->deselectRecordsAfterCompletion()
                ->visible(fn (): bool => $this->tab !== 'archive')
                ->modalHeading(fn (Collection $records): string => ($this->site() ? $this->site().' · ' : '').$records->count().' kayıt kaldırılsın mı?')
                ->modalSubmitActionLabel('Kaldır')->modalCancelActionLabel('Vazgeç')
                ->schema(function (Collection $records): array {
                    $sites = $records->flatMap(fn (array $r): array => array_column($r['sites'], 'site'))->countBy()->sortKeys()
                        ->map(fn (int $n, string $site): string => $site.' · '.$n)->all();

                    return [
                        CheckboxList::make('sites')->label('Siteler')->options($this->site() ? array_intersect_key($sites, [$this->site() => 1]) : $sites)
                            ->default($this->site() ? [$this->site()] : [])->required()->bulkToggleable(),
                        Toggle::make('active')->label('Etkin olanları da kaldır')->default(false),
                        Toggle::make('backup')->label('Yedek al')->default(true),
                        Checkbox::make('sure')->label('Onaylıyorum')->accepted()->validationMessages(['accepted' => 'Onay gerekli.']),
                    ];
                })
                ->action(fn (Collection $records, array $data) => $this->startJob('/api/bulk', [
                    'op' => 'remove', 'kind' => static::kind(), 'slugs' => $records->pluck('slug')->values()->all(),
                    'sites' => array_values($data['sites']), 'backup' => (bool) $data['backup'], 'inactive_only' => ! $data['active'],
                ])),
            BulkAction::make('bulkArchive')->label('Arşivle')->icon('heroicon-o-archive-box')->color('gray')->deselectRecordsAfterCompletion()
                ->visible(fn (): bool => $this->tab !== 'archive')
                ->action(fn (Collection $records) => $this->archive($records->pluck('slug')->values()->all(), true)),
            BulkAction::make('bulkUnarchive')->label('Arşivden çıkar')->icon('heroicon-o-archive-box-arrow-down')->color('gray')->deselectRecordsAfterCompletion()
                ->visible(fn (): bool => $this->tab === 'archive')
                ->action(fn (Collection $records) => $this->archive($records->where('archived_manual', true)->pluck('slug')->values()->all(), false)),
        ];
    }

    // ------------------------------------------------------------------ ust dugmeler

    /** @return array<int, Action> */
    protected function moreActions(): array
    {
        return [
            Action::make('restore')->label('Kaldırılanı geri yükle')->icon('heroicon-o-arrow-uturn-left')
                ->modalHeading('Geri yükle')->modalSubmitActionLabel('Geri yükle')->modalCancelActionLabel('Vazgeç')
                ->schema(fn (): array => [
                    Select::make('site')->label('Site')->options($this->siteNames())->default($this->site())->required()->searchable()->live()
                        ->afterStateUpdated(fn (Set $set) => $set('item', null)),
                    Select::make('item')->label(static::noun())->required()->searchable()->optionsLimit(1000)
                        ->options(fn (Get $get): array => $this->removedOptions((string) $get('site'))),
                ])
                ->action(function (array $data): void {
                    [$slug, $backup] = explode('|', (string) $data['item'], 2);
                    $this->restore((string) $data['site'], $slug, $backup);
                }),
        ];
    }

    protected function getHeaderActions(): array
    {
        $ready = fn (): array => WpUpdates::ready(static::kind());

        return [
            Action::make('all')->label('Tümünü güncelle')->icon('heroicon-o-arrow-down-tray')
                ->visible(fn (): bool => static::getNavigationBadge() !== null)
                ->modalHeading('Tümünü güncelle')->modalSubmitActionLabel('Güncelle')->modalCancelActionLabel('Vazgeç')
                ->schema(fn (): array => [
                    CheckboxList::make('items')->hiddenLabel()->required()->bulkToggleable()
                        ->options($o = array_map(fn (array $u): string => $u['name'].' '.$u['newest_version'].' · '.collect($u['targets'])->pluck('site')->implode(', '), $ready()))
                        ->default(array_keys($o)),
                ])
                ->action(fn (array $data) => $this->startJob('/api/update', [
                    'items' => collect($ready())->only($data['items'])->map(fn (array $u): array => [
                        'kind' => static::kind(), 'slug' => $u['slug'], 'version' => $u['newest'], 'sites' => collect($u['targets'])->pluck('site')->all(),
                    ])->values()->all(),
                ])),
            Action::make('scan')->label('Şimdi kontrol et')->icon('heroicon-o-arrow-path')->color('gray')
                ->action(fn () => $this->startJob('/api/scan')),
            Action::make('zip')->label('ZIP yükle')->icon('heroicon-o-arrow-up-tray')->color('gray')
                ->modalHeading('ZIP yükle')->modalSubmitActionLabel('Yükle')->modalCancelActionLabel('Vazgeç')
                ->schema([
                    FileUpload::make('zip')->hiddenLabel()->required()->storeFiles(false)->maxSize(150 * 1024)
                        ->acceptedFileTypes(['application/zip', 'application/x-zip-compressed', 'application/x-zip', 'application/octet-stream']),
                ])
                ->action(function (array $data): void {
                    try {
                        $res = WpEngine::upload($data['zip']->getRealPath(), $data['zip']->getClientOriginalName());
                    } catch (\Throwable $e) {
                        $this->fail($e, 'Yüklenemedi');

                        return;
                    } finally {
                        $data['zip']->delete();
                    }
                    $this->flushItems();
                    Notification::make()->success()->title($res['name'].' yüklendi')->send();
                    $this->replaceMountedAction('zipDeploy', ['kind' => $res['kind'], 'slug' => $res['slug'], 'version' => $res['version'], 'name' => $res['name']]);
                }),
            ActionGroup::make($this->moreActions())->label('Diğer')->icon('heroicon-m-ellipsis-vertical')->color('gray')->button(),
        ];
    }
}
