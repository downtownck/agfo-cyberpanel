<?php

namespace App\Filament\Widgets;

use App\Filament\Pages\WpPlugins;
use App\Filament\Pages\WpThemes;
use App\Support\WpUpdates;
use Filament\Widgets\StatsOverviewWidget;
use Filament\Widgets\StatsOverviewWidget\Stat;

/** Giris ekraninda bekleyen guncelleme sayisi; tiklaninca Eklentiler (ya da Temalar) acilir. */
class WpUpdatesStat extends StatsOverviewWidget
{
    protected static ?int $sort = -10;

    protected ?string $pollingInterval = null;

    public static function canView(): bool
    {
        return WpPlugins::canAccess();
    }

    protected function getStats(): array
    {
        try {
            $p = count(WpUpdates::ready('plugin'));
            $n = $p + count(WpUpdates::ready('theme'));
        } catch (\Throwable) {
            return [];
        }

        return [
            Stat::make('WordPress', $n ? $n.' güncelleme bekliyor' : 'Her şey güncel')
                ->description('Güncellemeler')->descriptionIcon('heroicon-o-arrow-right')
                ->color($n ? 'warning' : 'success')->url(($n && ! $p ? WpThemes::class : WpPlugins::class)::getUrl()),
        ];
    }
}
