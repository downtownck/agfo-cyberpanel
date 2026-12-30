<?php

namespace App\Filament\Pages;

use App\Filament\Concerns\TailscaleOnly;
use App\Http\Controllers\KayitlarController;
use BackedEnum;
use Filament\Pages\Page;
use Filament\Pages\PageConfiguration;
use Filament\Panel;
use Filament\Support\Enums\Width;
use Illuminate\Contracts\Support\Htmlable;
use Illuminate\Support\Facades\Route;
use UnitEnum;

/** AGFO Kayitlar: butun sitelerin form kayitlari. Dosyalari agfo-records paketi kurar ve gunceller. */
class Kayitlar extends Page
{
    use TailscaleOnly;

    protected static string|BackedEnum|null $navigationIcon = 'heroicon-o-inbox-stack';

    protected static string|UnitEnum|null $navigationGroup = 'Uygulamalar';

    protected static ?string $navigationLabel = 'Kayıtlar';

    protected static ?string $title = 'Kayıtlar';

    protected static ?string $slug = 'kayitlar';

    protected static ?int $navigationSort = 0;

    protected string $view = 'filament.pages.kayitlar';

    protected Width|string|null $maxContentWidth = 'full';

    public function getHeading(): string|Htmlable|null
    {
        return null;
    }

    public function getBreadcrumbs(): array
    {
        return [];
    }

    /** Ekranin veri adresleri; panelin oturum denetiminden gecer. */
    public static function routes(Panel $panel, ?PageConfiguration $configuration = null): void
    {
        parent::routes($panel, $configuration);
        Route::post('/kayitlar/veri/{islem}', [KayitlarController::class, 'veri'])->where('islem', '[a-z]{2,12}')->name('kayitlar.veri');
        Route::get('/kayitlar/dosya', [KayitlarController::class, 'dosya'])->name('kayitlar.dosya');
    }
}
