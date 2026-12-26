<?php

namespace App\Filament\Pages;

use App\Filament\Concerns\StartsWpJobs;
use App\Filament\Concerns\TailscaleOnly;
use App\Support\WpEngine;
use BackedEnum;
use Filament\Actions\Action;
use Filament\Actions\BulkAction;
use Filament\Forms\Components\Select;
use Filament\Notifications\Notification;
use Filament\Pages\Page;
use Filament\Tables\Columns\TextColumn;
use Filament\Tables\Concerns\InteractsWithTable;
use Filament\Tables\Contracts\HasTable;
use Filament\Tables\Enums\FiltersLayout;
use Filament\Tables\Filters\SelectFilter;
use Filament\Tables\Table;
use Illuminate\Support\Collection;
use UnitEnum;

/** Siteye gore: bir sitedeki eklentiler, kapali olanlari topluca kaldirma, geri yukleme. */
class WpSitePlugins extends Page implements HasTable
{
    use InteractsWithTable;
    use StartsWpJobs;
    use TailscaleOnly;

    protected static string | BackedEnum | null $navigationIcon = 'heroicon-o-trash';

    protected static string | UnitEnum | null $navigationGroup = 'WordPress';

    protected static ?string $navigationLabel = 'Eklenti temizliği';

    protected static ?string $title = 'Eklenti temizliği';

    protected static ?string $slug = 'wordpress/eklenti-temizligi';

    protected static ?int $navigationSort = 6;

    protected string $view = 'filament.pages.wp-table';

    public ?string $error = null;

    public ?string $at = null;

    /** @return array<string, string> */
    private function sites(): array
    {
        try {
            $sites = WpEngine::overview()['sites'] ?? [];
        } catch (\Throwable $e) {
            return [];
        }

        return array_combine($sites, $sites);
    }

    private function site(): ?string
    {
        $site = $this->tableFilters['site']['value'] ?? null;

        return is_string($site) && isset($this->sites()[$site]) ? $site : null;
    }

    /** @return array<string, array<string, mixed>> */
    public function rows(?string $search): array
    {
        $site = $this->site();
        $only = $this->tableFilters['active']['value'] ?? null;
        try {
            $data = WpEngine::overview();
            $this->at = $data['scanned_at'] ?? null;
            $this->error = null;
        } catch (\Throwable $e) {
            $this->error = $e->getMessage();

            return [];
        }
        $rows = [];
        foreach ($site ? $data['plugins'] ?? [] : [] as $p) {
            $s = collect($p['sites'])->firstWhere('site', $site);
            if (! $s || ($search && ! str_contains(mb_strtolower($p['slug'].' '.$p['name']), mb_strtolower($search)))) {
                continue;
            }
            $active = (bool) ($s['active'] ?? false);
            if (($only === 'off' && $active) || ($only === 'on' && ! $active)) {
                continue;
            }
            $rows[$site.'|'.$p['slug']] = ['site' => $site, 'slug' => $p['slug'], 'name' => $p['name'], 'own' => $p['own'],
                'version' => $s['version'], 'active' => $active];
        }

        return $rows;
    }

    public function table(Table $table): Table
    {
        return $table
            ->records(fn (?string $search): array => $this->rows($search))
            ->deferLoading()
            ->paginated(false)
            ->searchable()
            ->deferFilters(false)
            ->filtersLayout(FiltersLayout::AboveContent)
            ->filters([
                SelectFilter::make('site')->label('Site')->options(fn (): array => $this->sites())->searchable()->placeholder('Site seçin'),
                SelectFilter::make('active')->label('Durum')->options(['off' => 'Kapalı', 'on' => 'Etkin'])->default('off'),
            ])
            ->emptyStateHeading(fn (): string => $this->site() ? 'Eklenti yok' : 'Site seçin')
            ->columns([
                TextColumn::make('name')->label('Eklenti')->weight('semibold')->wrap()
                    ->description(fn (array $record): string => $record['slug']),
                TextColumn::make('version')->label('Sürüm'),
                TextColumn::make('own')->label('Kimin')->formatStateUsing(fn ($state): string => $state ? 'Bizim' : 'Diğer'),
                TextColumn::make('active')->label('Durum')->badge()
                    ->formatStateUsing(fn ($state): string => $state ? 'Etkin' : 'Kapalı')
                    ->color(fn ($state): string => $state ? 'success' : 'gray'),
            ])
            ->checkIfRecordIsSelectableUsing(fn (array $record): bool => ! $record['active'])
            ->recordActions([
                Action::make('rollback')->label('Eski sürüm')->icon('heroicon-o-arrow-uturn-left')->color('gray')
                    ->modalHeading(fn (array $record): string => $record['site'].' · '.$record['slug'])
                    ->modalSubmitActionLabel('Geri dön')->modalCancelActionLabel('Vazgeç')
                    ->schema(fn (array $record): array => [
                        Select::make('backup')->label('Yedek')->required()->options($this->backupOptions($record)),
                    ])
                    ->action(fn (array $record, array $data) => $this->restore($record['site'], $record['slug'], (string) $data['backup'])),
            ])
            ->toolbarActions([
                BulkAction::make('remove')->label('Seçilenleri kaldır')->icon('heroicon-o-trash')->color('danger')
                    ->requiresConfirmation()->deselectRecordsAfterCompletion()
                    ->modalHeading(fn (Collection $records): string => $this->site().' · '.$records->count().' eklenti')
                    ->modalDescription('Yedeklenir, geri yüklenebilir.')
                    ->modalSubmitActionLabel('Kaldır')->modalCancelActionLabel('Vazgeç')
                    ->action(function (Collection $records): void {
                        $slugs = $records->where('active', false)->pluck('slug')->values()->all();
                        if ($this->site() && $slugs) {
                            $this->startJob('/api/bulk', ['op' => 'remove', 'kind' => 'plugin', 'slugs' => $slugs,
                                'sites' => [$this->site()], 'backup' => true, 'inactive_only' => true]);
                        }
                    }),
            ]);
    }

    /** "20261226130501-1.2.0-removed.tar.gz" -> "26.12.2026 13:05 · 1.2.0" */
    public static function backupLabel(string $file): string
    {
        if (! preg_match('/^(\d{4})(\d\d)(\d\d)(\d\d)(\d\d)\d\d-(.+?)(-removed)?\.tar\.gz$/', $file, $m)) {
            return $file;
        }

        return "$m[3].$m[2].$m[1] $m[4]:$m[5] · $m[6]";
    }

    /** @return array<string, string> */
    private function backupOptions(array $record): array
    {
        try {
            $list = WpEngine::backups($record['site'], $record['slug'])['backups'];
        } catch (\Throwable $e) {
            $this->fail($e, 'Yedekler okunamadı');

            return [];
        }

        return collect($list)->mapWithKeys(fn (string $f): array => [$f => self::backupLabel($f)])->all();
    }

    /** @return array<string, string> */
    private function removedOptions(): array
    {
        if (! $this->site()) {
            return [];
        }
        try {
            $list = WpEngine::backups($this->site())['removed'];
        } catch (\Throwable $e) {
            $this->fail($e, 'Yedekler okunamadı');

            return [];
        }

        return collect($list)->mapWithKeys(fn (array $r): array => [$r['slug'].'|'.$r['backup'] => $r['slug'].' · '.self::backupLabel($r['backup'])])->all();
    }

    private function restore(string $site, string $slug, string $backup): void
    {
        try {
            $res = WpEngine::rollback($site, $slug, $backup);
            Notification::make()->success()->title($slug.' '.($res['version'] ?? '').' yüklendi')->send();
        } catch (\Throwable $e) {
            $this->fail($e);
        }
        $this->flushCachedTableRecords();
    }

    protected function getHeaderActions(): array
    {
        return [
            Action::make('restore')->label('Kaldırılanı geri yükle')->icon('heroicon-o-arrow-uturn-left')->color('gray')
                ->visible(fn (): bool => (bool) $this->site())
                ->modalHeading(fn (): string => $this->site().' · Geri yükle')
                ->modalSubmitActionLabel('Geri yükle')->modalCancelActionLabel('Vazgeç')
                ->schema(fn (): array => [
                    Select::make('item')->label('Eklenti')->required()->searchable()->optionsLimit(1000)->options($this->removedOptions()),
                ])
                ->action(function (array $data): void {
                    [$slug, $backup] = explode('|', (string) $data['item'], 2);
                    $this->restore((string) $this->site(), $slug, $backup);
                }),
        ];
    }
}
