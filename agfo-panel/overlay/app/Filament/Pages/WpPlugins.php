<?php

namespace App\Filament\Pages;

use App\Filament\Concerns\StartsWpJobs;
use App\Filament\Concerns\TailscaleOnly;
use App\Support\WpEngine;
use BackedEnum;
use Filament\Actions\Action;
use Filament\Forms\Components\CheckboxList;
use Filament\Pages\Page;
use Filament\Tables\Columns\TextColumn;
use Filament\Tables\Concerns\InteractsWithTable;
use Filament\Tables\Contracts\HasTable;
use Filament\Tables\Filters\SelectFilter;
use Filament\Tables\Table;
use Illuminate\Pagination\LengthAwarePaginator;
use UnitEnum;

/** Eklentiye gore: hangi surum hangi sitede, guncelle. */
class WpPlugins extends Page implements HasTable
{
    use InteractsWithTable;
    use StartsWpJobs;
    use TailscaleOnly;

    protected static string | BackedEnum | null $navigationIcon = 'heroicon-o-puzzle-piece';

    protected static string | UnitEnum | null $navigationGroup = 'WordPress';

    protected static ?string $navigationLabel = 'Eklentiler';

    protected static ?string $title = 'Eklentiler';

    protected static ?string $slug = 'wordpress/eklentiler';

    protected static ?int $navigationSort = 4;

    protected string $view = 'filament.pages.wp-table';

    public ?string $error = null;

    public ?string $at = null;

    /** @return array<string, array<string, mixed>> */
    public function rows(?string $search, ?array $filters): array
    {
        try {
            $data = WpEngine::overview();
            $this->at = $data['scanned_at'] ?? null;
            $this->error = null;
        } catch (\Throwable $e) {
            $this->error = $e->getMessage();

            return [];
        }
        $owner = $filters['owner']['value'] ?? null;
        $state = $filters['state']['value'] ?? null;
        $rows = [];
        foreach ($data['plugins'] ?? [] as $p) {
            if (! $p['sites']) {
                continue;
            }
            $older = count($p['behind']);
            if (($owner === 'own' && ! $p['own']) || ($owner === 'other' && $p['own'])
                || ($state === 'older' && ! $older) || ($state === 'clash' && ! $p['clash'])
                || ($search && ! str_contains(mb_strtolower($p['slug'].' '.$p['name']), mb_strtolower($search)))) {
                continue;
            }
            $p['older'] = $older;
            $p['count'] = count($p['sites']);
            $p['status'] = $older ? 'older' : ($p['clash'] ? 'clash' : 'ok');
            $rows[$p['slug']] = $p;
        }

        return $rows;
    }

    public function table(Table $table): Table
    {
        return $table
            ->records(function (?string $search, ?array $filters, int | string $page, int | string $recordsPerPage): LengthAwarePaginator {
                $rows = $this->rows($search, $filters);
                $per = $recordsPerPage === 'all' ? max(1, count($rows)) : (int) $recordsPerPage;

                return new LengthAwarePaginator(array_slice($rows, ((int) $page - 1) * $per, $per, true), count($rows), $per, (int) $page);
            })
            ->paginated([50, 100, 'all'])->defaultPaginationPageOption(50)
            ->searchable()
            ->emptyStateHeading('Eklenti yok')
            ->filters([
                SelectFilter::make('owner')->label('Kimin')->options(['own' => 'Bizim', 'other' => 'Diğer']),
                SelectFilter::make('state')->label('Durum')->options(['older' => 'Güncellenecek', 'clash' => 'İçerik farklı']),
            ])
            ->columns([
                TextColumn::make('name')->label('Eklenti')->weight('semibold')->wrap()
                    ->description(fn (array $record): string => $record['slug']),
                TextColumn::make('newest_version')->label('En yeni')->placeholder('—'),
                TextColumn::make('count')->label('Site'),
                TextColumn::make('status')->label('Durum')->badge()
                    ->formatStateUsing(fn (string $state, array $record): string => match ($state) {
                        'older' => $record['older'].' site eski',
                        'clash' => 'İçerik farklı',
                        default => 'Güncel',
                    })
                    ->color(fn (string $state): string => ['older' => 'warning', 'clash' => 'danger'][$state] ?? 'success'),
            ])
            ->recordActions([
                Action::make('update')->label('Güncelle')->icon('heroicon-o-arrow-up-tray')
                    ->visible(fn (array $record): bool => $record['older'] > 0 && $record['newest'])
                    ->modalHeading(fn (array $record): string => $record['slug'].' · '.$record['newest_version'])
                    ->modalSubmitActionLabel('Güncelle')->modalCancelActionLabel('Vazgeç')
                    ->schema(function (array $record): array {
                        $options = collect($record['sites'])->whereIn('site', $record['behind'])
                            ->mapWithKeys(fn (array $s): array => [$s['site'] => $s['site'].' · '.$s['version'].(empty($s['active']) ? ' · kapalı' : '')])->all();

                        return [
                            CheckboxList::make('sites')->label('Siteler')->options($options)
                                ->default(array_keys($options))->required()->bulkToggleable(),
                        ];
                    })
                    ->action(fn (array $record, array $data) => $this->startJob('/api/deploy', [
                        'slug' => $record['slug'], 'version' => $record['newest'], 'sites' => array_values($data['sites']), 'kind' => 'plugin', 'backup' => true,
                    ])),
                Action::make('where')->label('Siteler')->icon('heroicon-o-globe-alt')->color('gray')
                    ->modalHeading(fn (array $record): string => $record['name'])
                    ->modalContent(fn (array $record) => view('filament.pages.wp-plugin-sites', ['record' => $record]))
                    ->modalSubmitAction(false)->modalCancelActionLabel('Kapat'),
            ]);
    }

    protected function getHeaderActions(): array
    {
        return [
            Action::make('scan')->label('Tara')->icon('heroicon-o-arrow-path')->color('gray')
                ->action(fn () => $this->startJob('/api/scan')),
        ];
    }
}
