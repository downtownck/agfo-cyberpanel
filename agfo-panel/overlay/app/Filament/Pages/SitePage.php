<?php

namespace App\Filament\Pages;

use App\Filament\Concerns\TailscaleOnly;
use App\Support\Motor;
use Filament\Actions\Action;
use Filament\Forms\Components\Select;
use Filament\Forms\Components\TextInput;
use Filament\Notifications\Notification;
use Filament\Pages\Page;
use Livewire\Attributes\Locked;
use RuntimeException;
use Symfony\Component\HttpFoundation\StreamedResponse;
use Throwable;

/** Tek site: PHP, SSL ve veritabanlari. Siteler listesindeki "Yonet" dugmesinden acilir. */
class SitePage extends Page
{
    use TailscaleOnly;

    protected static ?string $slug = 'site';

    protected static ?string $title = 'Site';

    protected static bool $shouldRegisterNavigation = false;

    protected string $view = 'filament.pages.site';

    #[Locked]
    public string $d = '';

    /** @var array<string, mixed> */
    #[Locked]
    public array $s = [];

    #[Locked]
    public string $error = '';

    /** Bu ekrandan baslatilan is suruyor. */
    #[Locked]
    public bool $wait = false;

    public function mount(): void
    {
        $this->d = mb_substr((string) request()->query('d'), 0, 253);
        $this->load();
    }

    public function getTitle(): string
    {
        return $this->d ?: 'Site';
    }

    public function load(): void
    {
        try {
            $this->s = Motor::get('/site', ['d' => $this->d]);
            $this->error = '';
        } catch (RuntimeException $e) {
            $this->error = $e->getMessage();
        }
    }

    /** Is bitene kadar yoklanir. Web sunucusu yeniden baslarken yanit gecikebilir. */
    public function poll(): void
    {
        $this->load();
        $job = $this->s['job'] ?? [];
        if ($this->error !== '' || ! empty($job['busy'])) {
            return;
        }
        $this->wait = false;
        ($job['state'] ?? '') === 'completed'
            ? Notification::make()->success()->title(($job['name'] ?? 'İş').': tamam')->send()
            : Notification::make()->danger()->persistent()->title(($job['name'] ?? 'İş').' yapılamadı')->body(e($job['error'] ?? 'Bilinmeyen hata'))->send();
    }

    private function start(string $path, array $data = []): void
    {
        $this->attempt(function () use ($path, $data): void {
            Motor::post($path, ['domain' => $this->d] + $data);
            $this->wait = true;
        });
    }

    private function attempt(callable $do): void
    {
        try {
            $do();
        } catch (Throwable $e) {
            report_if(! $e instanceof RuntimeException, $e);
            Notification::make()->danger()->title('Olmadı')->body(e($e instanceof RuntimeException ? $e->getMessage() : 'Beklenmeyen hata'))->send();
        }
    }

    public function phpAction(): Action
    {
        return Action::make('php')->label('Sürümü değiştir')->color('gray')->icon('heroicon-o-code-bracket')->disabled(fn (): bool => $this->wait)
            ->visible(fn (): bool => ! empty($this->s['can']['php']) && count($this->s['php_versions'] ?? []) > 1)
            ->modalHeading('PHP sürümü')->modalWidth('sm')->modalSubmitActionLabel('Değiştir')->fillForm(fn (): array => ['php' => $this->s['php']])
            ->schema([Select::make('php')->label('Sürüm')->options(fn (): array => array_combine($this->s['php_versions'], $this->s['php_versions']))->required()->selectablePlaceholder(false)])
            ->action(fn (array $data) => $data['php'] === $this->s['php'] ? null : $this->start('/site/php', ['php' => $data['php']]));
    }

    public function restartAction(): Action
    {
        return Action::make('restart')->label('Yeniden başlat')->color('gray')->icon('heroicon-o-arrow-path')->disabled(fn (): bool => $this->wait)
            ->visible(fn (): bool => ! empty($this->s['can']['php']))->action(fn () => $this->start('/site/php-restart'));
    }

    public function sslAction(): Action
    {
        return Action::make('ssl')->label(fn (): string => empty($this->s['ssl']) ? 'SSL al' : 'SSL yenile')->icon('heroicon-o-lock-closed')->disabled(fn (): bool => $this->wait)
            ->color(fn (): string => empty($this->s['ssl']) ? 'primary' : 'gray')->visible(fn (): bool => ! empty($this->s['can']['ssl']))->action(fn () => $this->start('/site/ssl'));
    }

    public function dbAddAction(): Action
    {
        return Action::make('dbAdd')->label('Veritabanı ekle')->icon('heroicon-o-plus')->visible(fn (): bool => ! empty($this->s['can']['db']))
            ->modalWidth('sm')->modalSubmitActionLabel('Ekle')
            ->schema([TextInput::make('label')->label('Ad')->prefix(fn (): string => ($this->s['user'] ?? '').'_')->required()->maxLength(10)->regex('/^[a-z0-9]+$/')
                ->validationMessages(['regex' => 'Yalnız küçük harf ve rakam.'])])
            ->action(fn (array $data) => $this->attempt(fn () => $this->show(Motor::post('/site/db/create', ['domain' => $this->d, 'label' => $data['label']]))));
    }

    public function dbPasswordAction(): Action
    {
        return Action::make('dbPassword')->label('Yeni şifre')->link()->icon('heroicon-o-key')->color('gray')->requiresConfirmation()
            ->modalHeading(fn (array $arguments): string => $arguments['db'])->modalDescription('Eski şifre hemen geçersiz olur.')->modalSubmitActionLabel('Yeni şifre üret')
            ->action(fn (array $arguments) => $this->attempt(fn () => $this->show(Motor::post('/site/db/password', ['domain' => $this->d, 'db' => $arguments['db']]))));
    }

    public function dbDeleteAction(): Action
    {
        return Action::make('dbDelete')->label('Sil')->link()->icon('heroicon-o-trash')->color('danger')->modalWidth('sm')->modalSubmitActionLabel('Sil')
            ->modalHeading(fn (array $arguments): string => $arguments['db'].' silinsin mi?')->modalDescription('Önce yedeği alınır.')
            ->schema([TextInput::make('confirm')->label('Onay için veritabanının adını yazın')->autocomplete('off')->required()])
            ->action(fn (array $arguments, array $data) => $this->attempt(function () use ($arguments, $data): void {
                Motor::post('/site/db/delete', ['domain' => $this->d, 'db' => $arguments['db'], 'confirm' => trim($data['confirm'])]);
                Notification::make()->success()->title($arguments['db'].' silindi')->send();
                $this->load();
            }));
    }

    public function dbDumpAction(): Action
    {
        return Action::make('dbDump')->label('İndir')->link()->icon('heroicon-o-arrow-down-tray')->color('gray')
            ->action(function (array $arguments): ?StreamedResponse {
                try {
                    $data = Motor::dump($this->d, $arguments['db']);
                } catch (RuntimeException $e) {
                    Notification::make()->danger()->title('İndirilemedi')->body(e($e->getMessage()))->send();

                    return null;
                }

                return response()->streamDownload(fn () => print($data), $arguments['db'].'-'.now('Europe/Istanbul')->format('Ymd-Hi').'.sql.gz', ['Content-Type' => 'application/gzip']);
            });
    }

    /** Sifre bir kez gosterilir. */
    private function show(array $r): void
    {
        $line = fn (string $k, string $v): string => $k.': <code style="user-select:all;word-break:break-all">'.e($v).'</code>';
        Notification::make()->success()->persistent()->title($r['name'])
            ->body(implode('<br>', [$line('Kullanıcı', $r['user']), $line('Şifre', $r['password']), $line('Sunucu', 'localhost'), 'Şifre bir daha gösterilmez.']))->send();
        $this->load();
    }
}
