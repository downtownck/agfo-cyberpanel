<?php

namespace App\Filament\Pages;

use App\Filament\Concerns\StartsWpJobs;
use App\Filament\Concerns\TailscaleOnly;
use App\Support\WpEngine;
use BackedEnum;
use Filament\Actions\Action;
use Filament\Forms\Components\CheckboxList;
use Filament\Forms\Components\Select;
use Filament\Notifications\Notification;
use Filament\Pages\Page;
use Filament\Tables\Columns\TextColumn;
use Filament\Tables\Concerns\InteractsWithTable;
use Filament\Tables\Contracts\HasTable;
use Filament\Tables\Filters\SelectFilter;
use Filament\Tables\Table;
use UnitEnum;

/** Eklentiye gore: hangi surum hangi sitede, guncelle, onayla. */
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
            $older = count(array_filter($p['sites'], fn (array $s): bool => $s['state'] === 'older'));
            if (($owner === 'own' && ! $p['own']) || ($owner === 'other' && $p['own'])
                || ($state === 'older' && ! $older) || ($state === 'pending' && ! $p['pending'])
                || ($search && ! str_contains(mb_strtolower($p['slug'].' '.$p['name']), mb_strtolower($search)))) {
                continue;
            }
            $p['older'] = $older;
            $p['count'] = count($p['sites']);
            $p['status'] = $older ? 'older' : ($p['pending'] ? 'pending' : 'ok');
            $rows[$p['slug']] = $p;
        }

        return $rows;
    }

    public function table(Table $table): Table
    {
        return $table
            ->records(fn (?string $search, ?array $filters): array => $this->rows($search, $filters))
            ->deferLoading()
            ->paginated(false)
            ->searchable()
            ->emptyStateHeading('Eklenti yok')
            ->filters([
                SelectFilter::make('owner')->label('Kimin')->options(['own' => 'Bizim', 'other' => 'Diğer']),
                SelectFilter::make('state')->label('Durum')->options(['older' => 'Güncellenecek', 'pending' => 'Onay bekliyor']),
            ])
            ->columns([
                TextColumn::make('name')->label('Eklenti')->weight('semibold')->wrap()
                    ->description(fn (array $record): string => $record['slug']),
                TextColumn::make('latest_version')->label('Son sürüm')->placeholder('—'),
                TextColumn::make('count')->label('Site'),
                TextColumn::make('status')->label('Durum')->badge()
                    ->formatStateUsing(fn (string $state, array $record): string => match ($state) {
                        'older' => $record['older'].' site eski',
                        'pending' => 'Onay bekliyor',
                        default => 'Güncel',
                    })
                    ->color(fn (string $state): string => ['older' => 'warning', 'pending' => 'info'][$state] ?? 'success'),
            ])
            ->recordActions([
                Action::make('update')->label('Güncelle')->icon('heroicon-o-arrow-up-tray')
                    ->visible(fn (array $record): bool => $record['older'] > 0)
                    ->modalHeading(fn (array $record): string => $record['slug'].' · '.$record['latest_version'])
                    ->modalSubmitActionLabel('Güncelle')->modalCancelActionLabel('Vazgeç')
                    ->schema(function (array $record): array {
                        $options = collect($record['sites'])->where('state', 'older')
                            ->mapWithKeys(fn (array $s): array => [$s['site'] => $s['site'].' · '.$s['version']])->all();

                        return [
                            CheckboxList::make('sites')->label('Siteler')->options($options)
                                ->default(array_keys($options))->required()->bulkToggleable(),
                        ];
                    })
                    ->action(fn (array $record, array $data) => $this->startJob('/api/deploy', [
                        'slug' => $record['slug'], 'sites' => array_values($data['sites']), 'kind' => 'plugin', 'backup' => true,
                    ])),
                Action::make('approve')->label('Onayla')->icon('heroicon-o-check-badge')->color('gray')
                    ->visible(fn (array $record): bool => (bool) $record['pending'])
                    ->modalHeading(fn (array $record): string => $record['slug'].' · Sürüm onayla')
                    ->modalSubmitActionLabel('Onayla')->modalCancelActionLabel('Vazgeç')
                    ->schema(fn (array $record): array => [
                        Select::make('version')->label('Sürüm')->required()
                            ->options(array_combine($record['pending'], $record['pending'])),
                    ])
                    ->action(function (array $record, array $data): void {
                        try {
                            WpEngine::approve($record['slug'], (string) $data['version']);
                            Notification::make()->success()->title('Onaylandı')->send();
                        } catch (\Throwable $e) {
                            $this->fail($e);
                        }
                        $this->flushCachedTableRecords();
                    }),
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
