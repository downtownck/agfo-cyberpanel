<?php

namespace App\Filament\Pages;

use BackedEnum;

class WpThemes extends WpItems
{
    protected static string | BackedEnum | null $navigationIcon = 'heroicon-o-swatch';

    protected static ?string $navigationLabel = 'Temalar';

    protected static ?string $title = 'Temalar';

    protected static ?string $slug = 'wordpress/temalar';

    protected static ?int $navigationSort = 1;

    public static function kind(): string
    {
        return 'theme';
    }

    protected static function noun(): string
    {
        return 'Tema';
    }

    public static function tabs(): array
    {
        return ['updates' => 'Güncellenecek', 'all' => 'Tümü', 'clash' => 'İçerik farklı', 'archive' => 'Arşiv'];
    }
}
