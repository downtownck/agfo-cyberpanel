<?php

namespace App\Filament\Pages;

use App\Filament\Concerns\BacksUpSites;
use App\Filament\Concerns\TailscaleOnly;
use App\Support\WpEngine;
use BackedEnum;
use Filament\Actions\Action;
use Filament\Pages\Page;
use Filament\Tables\Columns\TextColumn;
use Filament\Tables\Concerns\InteractsWithTable;
use Filament\Tables\Contracts\HasTable;
use Filament\Tables\Enums\FiltersLayout;
use Filament\Tables\Filters\SelectFilter;
use Filament\Tables\Table;
use UnitEnum;

/** Sitelerin tam yedekleri (dosya + veritabani). */
class WpBackups extends Page implements HasTable
{
    use BacksUpSites;
    use InteractsWithTable;
    use TailscaleOnly;

    protected static string | BackedEnum | null $navigationIcon = 'heroicon-o-circle-stack';

    protected static string | UnitEnum | null $navigationGroup = 'WordPress';

    protected static ?string $navigationLabel = 'Yedekler';

    protected static ?string $title = 'Yedekler';

    protected static ?string $slug = 'wordpress/yedekler';

    protected static ?int $navigationSort = 3;

    protected string $view = 'filament.pages.wp-backups';

    public ?string $error = null;

    public bool $busy = false;

    public function tick(): void
    {
        WpEngine::siteBackups(true);
        $this->flushCachedTableRecords();
    }

    /** @return array<string, array<string, mixed>> */
    public function rows(?string $search): array
    {
        try {
            $data = WpEngine::siteBackups();
            $this->error = implode(' · ', array_map(fn ($k, $v) => $k.': '.$v, array_keys($data['errors'] ?? []), $data['errors'] ?? [])) ?: null;
        } catch (\Throwable $e) {
            $this->error = $e->getMessage();
            $this->busy = false;

            return [];
        }
        $this->busy = (bool) collect($data['rows'])->firstWhere('running', true);
        $server = $this->tableFilters['server']['value'] ?? null;
        $only = $this->tableFilters['only']['value'] ?? null;
        $rows = [];
        foreach ($data['rows'] as $r) {
            if (($server && $r['server'] !== $server) || ($only === 'none' && $r['last']) || ($only === 'some' && ! $r['last'])
                || ($search && ! str_contains($r['domain'], mb_strtolower($search)))) {
                continue;
            }
            $r['status'] = $r['running'] ? 'running' : ($r['last'] ? 'ok' : ($r['count'] ? 'failed' : 'none'));
            $rows[$r['server'].'|'.$r['domain']] = $r;
        }

        return $rows;
    }

    public function table(Table $table): Table
    {
        return $table
            ->records(fn (?string $search): array => $this->rows($search))
            ->paginated(false)
            ->searchable()
            ->deferFilters(false)
            ->filtersLayout(FiltersLayout::AboveContent)
            ->filters([
                SelectFilter::make('server')->label('Sunucu')->options(WpEngine::SERVERS)->placeholder('Hepsi'),
                SelectFilter::make('only')->label('Yedek')->options(['none' => 'Yedeksiz', 'some' => 'Yedekli'])->placeholder('Hepsi'),
            ])
            ->emptyStateHeading('Site yok')
            ->columns([
                TextColumn::make('domain')->label('Site')->weight('semibold'),
                TextColumn::make('server_label')->label('Sunucu'),
                TextColumn::make('wordpress_version')->label('WordPress')->placeholder('—'),
                TextColumn::make('count')->label('Yedek'),
                TextColumn::make('last')->label('Son yedek')->placeholder('—')->state(fn (array $record): ?string => WpEngine::when($record['last']) ?: null),
                TextColumn::make('status')->label('Durum')->badge()
                    ->formatStateUsing(fn (string $state): string => ['running' => 'Sürüyor', 'ok' => 'Yedekli', 'none' => 'Yedek yok', 'failed' => 'Yedek olmadı'][$state])
                    ->color(fn (string $state): string => ['running' => 'info', 'ok' => 'success', 'none' => 'warning', 'failed' => 'danger'][$state]),
            ])
            ->recordUrl(fn (array $record): string => WpBackupSite::getUrl(['sunucu' => $record['server'], 'site' => $record['domain']]))
            ->recordActions([
                Action::make('backup')->label('Yedekle')->button()->icon('heroicon-o-arrow-down-on-square')
                    ->visible(fn (array $record): bool => ! $record['running'])
                    ->modalHeading(fn (array $record): string => $record['domain'].' · Yedekle')
                    ->modalSubmitActionLabel('Yedekle')->modalCancelActionLabel('Vazgeç')
                    ->schema([self::components()])
                    ->action(fn (array $record, array $data) => $this->backup($record['server'], $record['domain'], $data['components'])),
                Action::make('open')->label('Yedekler')->icon('heroicon-o-folder-open')->color('gray')
                    ->url(fn (array $record): string => WpBackupSite::getUrl(['sunucu' => $record['server'], 'site' => $record['domain']])),
            ]);
    }

    protected function getHeaderActions(): array
    {
        return [
            Action::make('refresh')->label('Yenile')->icon('heroicon-o-arrow-path')->color('gray')->action(fn () => $this->tick()),
        ];
    }
}
