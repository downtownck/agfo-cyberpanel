<?php

namespace App\Filament\Concerns;

use App\Support\WpEngine;
use Filament\Forms\Components\CheckboxList;
use Filament\Notifications\Notification;

trait BacksUpSites
{
    public const COMPONENTS = ['files' => 'Dosyalar', 'database' => 'Veritabanı'];

    /** @param array<int, string>|null $only */
    protected static function components(?array $only = null): CheckboxList
    {
        $options = $only === null ? self::COMPONENTS : array_intersect_key(self::COMPONENTS, array_flip($only));

        return CheckboxList::make('components')->label('İçerik')->hiddenLabel()->options($options)->default(array_keys($options))->required();
    }

    /** @param array<int, string> $components */
    protected function backup(string $server, string $site, array $components): void
    {
        try {
            WpEngine::siteBackup($server, $site, array_values($components));
            Notification::make()->success()->title($site.' yedekleniyor')->send();
        } catch (\Throwable $e) {
            Notification::make()->danger()->title('Yedeklenemedi')->body($e->getMessage())->persistent()->send();
        }
        $this->busy = true;
        $this->flushCachedTableRecords();
    }
}
