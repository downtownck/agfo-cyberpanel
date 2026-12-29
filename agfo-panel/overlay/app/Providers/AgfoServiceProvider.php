<?php

namespace App\Providers;

use App\Http\Controllers\AiApiController;
use App\Http\Controllers\AiKeysController;
use App\Http\Controllers\AiTestController;
use App\Http\Controllers\AiTextController;
use App\Support\Ready;
use App\Support\Tema;
use Filament\Http\Middleware\Authenticate;
use Filament\Panel;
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

        Panel::configureUsing(fn (Panel $panel): Panel => $panel // logo ve sekme simgesi
            ->brandName('AGFO Panel')
            ->brandLogo(fn () => view('agfo.logo'))
            ->brandLogoHeight(fn (): string => auth()->check() ? '2.25rem' : '3.5rem')
            ->favicon(fn (): string => asset('agfo/icon.svg').'?v=1'));
    }

    public function boot(): void
    {
        if (! $this->app->routesAreCached()) { // AI Manager kopyalari: tarayici oturumu yok; site anahtari ve sunucu adresi aranir
            Route::post('/wp-json/agfo-ai/v1/hub/keys', AiKeysController::class)->middleware('throttle:120,1');
            Route::middleware('throttle:120,1')->prefix('ai/v1')->group(function (): void { // AGFO uygulamalari
                Route::get('models', [AiApiController::class, 'models']);
                Route::post('chat/completions', [AiApiController::class, 'chat']);
            });
            Route::post('admin/ai-metin', AiTextController::class)->middleware(['web', 'panel:admin', Authenticate::class]);
            Route::middleware(['web', 'panel:admin', Authenticate::class])->prefix('admin/ai-test')->group(function (): void {
                Route::get('modeller', [AiTestController::class, 'models']);
                Route::post('baslat', [AiTestController::class, 'start']);
                Route::post('calistir', [AiTestController::class, 'run']);
            });
        }

        // Eklenti ve tema ZIP'leri: Livewire'in 12 MB siniri yerine motorun siniri (150 MB).
        config(['livewire.temporary_file_upload.rules' => ['required', 'file', 'max:153600']]);

        FilamentView::registerRenderHook(PanelsRenderHook::HEAD_START, fn (): string => Tema::script());
        FilamentView::registerRenderHook(PanelsRenderHook::USER_MENU_BEFORE, fn () => view('agfo.tema'));
        FilamentView::registerRenderHook(PanelsRenderHook::HEAD_END, fn (): string => '<link rel="stylesheet" href="'
            .asset('css/agfo/theme.css').'?v='.@filemtime(public_path('css/agfo/theme.css')).'">');
        FilamentView::registerRenderHook(PanelsRenderHook::HEAD_END, fn (): string => '<link rel="apple-touch-icon" href="'.asset('agfo/icon-180.png').'">');
        FilamentView::registerRenderHook(PanelsRenderHook::HEAD_END, fn (): string => Ready::css());
    }
}
