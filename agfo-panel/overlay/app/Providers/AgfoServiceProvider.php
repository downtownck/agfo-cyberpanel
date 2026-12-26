<?php

namespace App\Providers;

use App\Http\Controllers\AiKeysController;
use Filament\Support\Facades\FilamentView;
use Filament\View\PanelsRenderHook;
use Illuminate\Support\Facades\Route;
use Illuminate\Support\ServiceProvider;

class AgfoServiceProvider extends ServiceProvider
{
    public function register(): void
    {
        if (is_file(app_path('Providers/DcServiceProvider.php'))) { // ek ekranlar (ayri paket)
            $this->app->register(DcServiceProvider::class);
        }
    }

    public function boot(): void
    {
        if (! $this->app->routesAreCached()) { // AI Manager kopyalari: tarayici oturumu yok; site anahtari ve sunucu adresi aranir
            Route::post('/wp-json/agfo-ai/v1/hub/keys', AiKeysController::class)->middleware('throttle:120,1');
        }

        // Eklenti ve tema ZIP'leri: Livewire'in 12 MB siniri yerine motorun siniri (150 MB).
        config(['livewire.temporary_file_upload.rules' => ['required', 'file', 'max:153600']]);

        FilamentView::registerRenderHook(PanelsRenderHook::HEAD_END, fn (): string => '<link rel="stylesheet" href="'
            .asset('css/agfo/theme.css').'?v='.@filemtime(public_path('css/agfo/theme.css')).'">');
    }
}
