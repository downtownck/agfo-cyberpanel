<?php

namespace App\Filament\Widgets;

use App\Filament\Pages\WpUpdates;
use Filament\Widgets\StatsOverviewWidget;
use Filament\Widgets\StatsOverviewWidget\Stat;

/** Giris ekraninda bekleyen guncelleme sayisi; tiklaninca Guncellemeler acilir. */
class WpUpdatesStat extends StatsOverviewWidget
{
    protected static ?int $sort = -10;

    protected ?string $pollingInterval = null;

    public static function canView(): bool
    {
        return WpUpdates::canAccess();
    }

    protected function getStats(): array
    {
        try {
            $n = count(WpUpdates::ready());
        } catch (\Throwable) {
            return [];
        }

        return [
            Stat::make('WordPress', $n ? $n.' güncelleme bekliyor' : 'Her şey güncel')
                ->description('Güncellemeler')->descriptionIcon('heroicon-o-arrow-right')
                ->color($n ? 'warning' : 'success')->url(WpUpdates::getUrl()),
        ];
    }
}
