<?php

namespace App\Filament\Pages;

use App\Filament\Concerns\TailscaleOnly;
use App\Support\WpEngine;
use BackedEnum;
use Filament\Actions\Action;
use Filament\Notifications\Notification;
use Filament\Pages\Page;
use Filament\Tables\Columns\TextColumn;
use Filament\Tables\Concerns\InteractsWithTable;
use Filament\Tables\Contracts\HasTable;
use Filament\Tables\Table;
use UnitEnum;

class WpSites extends Page implements HasTable
{
    use InteractsWithTable;
    use TailscaleOnly;

    protected static string | BackedEnum | null $navigationIcon = 'heroicon-o-globe-alt';

    protected static string | UnitEnum | null $navigationGroup = 'WordPress';

    protected static ?string $navigationLabel = 'Siteler';

    protected static ?string $title = 'Siteler';

    protected static ?string $slug = 'wordpress/siteler';

    protected static ?int $navigationSort = 2;

    protected string $view = 'filament.pages.wp-table';

    public ?string $error = null;

    public ?string $at = null;

    public string $free = '';

    public function getSubheading(): ?string
    {
        return $this->free ? 'Boş disk: '.$this->free : null;
    }

    /** @return array<string, array<string, mixed>> */
    public function rows(?string $search = null): array
    {
        try {
            $data = WpEngine::health();
            $this->error = implode(' · ', array_map(fn ($k, $v) => $k.': '.$v, array_keys($data['errors'] ?? []), $data['errors'] ?? [])) ?: null;
            $this->at = $data['at'] ?? null;
            $this->free = collect($data['disks'] ?? [])->map(fn (array $d): string => $d['label'].' '.WpEngine::size($d['free']))->implode(' · ');
        } catch (\Throwable $e) {
            $this->error = $e->getMessage();

            return [];
        }
        $rows = [];
        foreach ($data['sites'] ?? [] as $r) {
            if (! $search || str_contains($r['site'], mb_strtolower($search))) {
                $rows[$r['server'].'|'.$r['site']] = $r;
            }
        }

        return $rows;
    }

    public function table(Table $table): Table
    {
        return $table
            ->records(fn (?string $search): array => $this->rows($search))
            ->paginated(false)
            ->searchable()
            ->emptyStateHeading('Site yok')
            ->columns([
                TextColumn::make('site')->label('Site')->weight('semibold')
                    ->url(fn (array $record): string => 'https://'.$record['site'], true),
                TextColumn::make('server_label')->label('Sunucu'),
                TextColumn::make('level')->label('Durum')->badge()
                    ->formatStateUsing(fn (string $state): string => ['ok' => 'Sağlam', 'warn' => 'Uyarı', 'err' => 'Sorun'][$state] ?? $state)
                    ->color(fn (string $state): string => ['ok' => 'success', 'warn' => 'warning', 'err' => 'danger'][$state] ?? 'gray'),
                TextColumn::make('http')->label('HTTP'),
                TextColumn::make('ms')->label('Süre')->suffix(' ms'),
                TextColumn::make('ssl_days')->label('SSL')->suffix(' gün')->placeholder('—'),
                TextColumn::make('wp')->label('WordPress'),
                TextColumn::make('php')->label('PHP'),
                TextColumn::make('disk')->label('Disk')->formatStateUsing(fn ($state): string => WpEngine::size($state))->placeholder('—'),
                TextColumn::make('fatals_24h')->label('24 sa hata')
                    ->color(fn ($state): string => $state ? 'danger' : 'gray')
                    ->tooltip(fn (array $record): ?string => ($record['last_fatal'] ?? '') ?: null),
            ])
            ->recordActions([
                Action::make('admin')->label('wp-admin')->icon('heroicon-o-arrow-top-right-on-square')->color('gray')
                    ->url(fn (array $record): string => 'https://'.$record['site'].'/wp-admin/', true),
            ]);
    }

    protected function getHeaderActions(): array
    {
        return [
            Action::make('refresh')->label('Yenile')->icon('heroicon-o-arrow-path')->color('gray')
                ->action(function (): void {
                    try {
                        WpEngine::healthRefresh();
                        Notification::make()->success()->title('Yenilendi')->send();
                    } catch (\Throwable $e) {
                        Notification::make()->danger()->title('Yenilenemedi')->body($e->getMessage())->send();
                    }
                    $this->flushCachedTableRecords();
                }),
        ];
    }
}
