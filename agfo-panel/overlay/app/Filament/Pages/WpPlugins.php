<?php

namespace App\Filament\Pages;

use App\Support\WpEngine;
use BackedEnum;
use Filament\Actions\Action;
use Filament\Notifications\Notification;

class WpPlugins extends WpItems
{
    protected static string | BackedEnum | null $navigationIcon = 'heroicon-o-puzzle-piece';

    protected static ?string $navigationLabel = 'Eklentiler';

    protected static ?string $title = 'Eklentiler';

    protected static ?string $slug = 'wordpress/eklentiler';

    protected static ?int $navigationSort = 0;

    public static function kind(): string
    {
        return 'plugin';
    }

    protected static function noun(): string
    {
        return 'Eklenti';
    }

    public static function tabs(): array
    {
        return ['updates' => 'Güncellenecek', 'all' => 'Tümü', 'clash' => 'İçerik farklı', 'main' => 'Ana siteler', 'archive' => 'Arşiv'];
    }

    protected function moreActions(): array
    {
        try {
            $auto = WpEngine::overview()['mesh_auto'] ?? null;
        } catch (\Throwable) {
            $auto = null;
        }

        return [
            ...parent::moreActions(),
            Action::make('auto')->label('Otomatik güncelleme: '.($auto ? 'Açık' : 'Kapalı'))->visible($auto !== null)
                ->icon($auto ? 'heroicon-o-bolt' : 'heroicon-o-bolt-slash')->color($auto ? 'danger' : 'gray')
                ->requiresConfirmation()->modalDescription(null)
                ->modalHeading($auto ? 'Otomatik güncelleme kapatılsın mı?' : 'Otomatik güncelleme açılsın mı?')
                ->modalSubmitActionLabel($auto ? 'Kapat' : 'Aç')->modalCancelActionLabel('Vazgeç')
                ->action(function () use ($auto): void {
                    try {
                        $res = WpEngine::meshAuto(! $auto);
                        Notification::make()->success()->title('Otomatik güncelleme '.($res['on'] ? 'açık' : 'kapalı'))->send();
                    } catch (\Throwable $e) {
                        $this->fail($e);
                    }
                    $this->redirect(static::getUrl());
                }),
        ];
    }
}
