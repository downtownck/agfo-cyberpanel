<?php

namespace App\Filament\Pages;

use App\Filament\Concerns\TailscaleOnly;
use App\Support\Motor;
use Filament\Actions\Action;
use Filament\Forms\Components\Select;
use Filament\Forms\Components\TextInput;
use Filament\Notifications\Notification;
use Filament\Pages\Page;
use Filament\Schemas\Components\Utilities\Get;
use Livewire\Attributes\Locked;
use RuntimeException;
use Throwable;

/** Sunucunun kendi maili (AGFO Motor): alan adlari, adresler, yonlendirmeler, gonderim. */
class MailPage extends Page
{
    use TailscaleOnly;

    protected static ?string $slug = 'mail';

    protected static ?string $title = 'Mail';

    protected static bool $shouldRegisterNavigation = false; // menu satiri DcServiceProvider'da

    protected string $view = 'filament.pages.mail';

    private const OUT = ['off' => 'Kapalı', 'direct' => 'Doğrudan', 'relay' => 'SMTP hizmeti'];

    /** @var array<string, mixed> */
    #[Locked]
    public array $m = [];

    #[Locked]
    public string $error = '';

    public function mount(): void
    {
        $this->load();
    }

    public function load(): void
    {
        try {
            $this->m = Motor::get('/mail');
            $this->error = empty($this->m['ready']) ? 'Bu sunucuda mail kurulu değil.' : '';
        } catch (RuntimeException $e) {
            $this->error = $e->getMessage();
        }
    }

    public function outLabel(): string
    {
        $o = $this->m['out'] ?? [];

        return (self::OUT[$o['mode'] ?? 'off'] ?? '—').(($o['mode'] ?? '') === 'relay' ? ' · '.$o['host'] : '');
    }

    /** @param array<string, mixed> $data */
    private function send(string $op, array $data, ?callable $done = null): void
    {
        try {
            $r = Motor::post('/mail/do', ['op' => $op] + $data);
            $done ? $done($r) : Notification::make()->success()->title('Tamam')->send();
        } catch (Throwable $e) {
            report_if(! $e instanceof RuntimeException, $e);
            Notification::make()->danger()->title('Olmadı')->body(e($e instanceof RuntimeException ? $e->getMessage() : 'Beklenmeyen hata'))->send();
        }
        $this->load();
    }

    /** Webmail'e tek kullanimlik giris adresi; dugmenin actigi sekmeye yazilir. */
    public function webmail(string $email): ?string
    {
        $url = null;
        $this->send('webmail', ['email' => $email], function (array $r) use (&$url): void {
            $url = (string) $r['url'];
        });

        return $url !== null && str_starts_with($url, 'https://') ? $url : null;
    }

    /** Uretilen sifre bir kez gosterilir. */
    private function saved(array $r): void
    {
        $n = Notification::make()->success()->title($r['email']);
        isset($r['password'])
            ? $n->persistent()->body('Şifre: <code style="user-select:all;word-break:break-all">'.e($r['password']).'</code><br>Şifre bir daha gösterilmez.')->send()
            : $n->body('Kaydedildi')->send();
    }

    private static function local(string $label, string $domain): TextInput
    {
        return TextInput::make('local')->label($label)->required()->maxLength(64)->regex('/^[a-zA-Z0-9]([a-zA-Z0-9._-]*[a-zA-Z0-9])?$/')
            ->validationMessages(['regex' => 'Yalnız harf, rakam, nokta, tire.'])->autocomplete('off')
            ->suffix('@'.$domain);
    }

    private static function password(): TextInput
    {
        return TextInput::make('password')->label('Şifre')->password()->revealable()->placeholder('Boş: üretilir')->minLength(12)->maxLength(128)->autocomplete('new-password');
    }

    public function domainAddAction(): Action
    {
        return Action::make('domainAdd')->label('Alan adı ekle')->icon('heroicon-o-plus')->visible(fn (): bool => ! empty($this->m['free']))
            ->modalWidth('sm')->modalSubmitActionLabel('Ekle')
            ->schema([Select::make('domain')->label('Alan adı')->options(fn (): array => array_combine($this->m['free'], $this->m['free']))->required()])
            ->action(fn (array $data) => $this->send('domain-add', $data));
    }

    public function domainRemoveAction(): Action
    {
        return Action::make('domainRemove')->label('Maili kapat')->link()->color('danger')->requiresConfirmation()
            ->modalHeading(fn (array $arguments): string => $arguments['d'].' maili kapansın mı?')->modalSubmitActionLabel('Kapat')
            ->action(fn (array $arguments) => $this->send('domain-remove', ['domain' => $arguments['d']]));
    }

    public function dnsAction(): Action
    {
        return Action::make('dns')->label('DNS kayıtları')->link()->color('gray')->icon('heroicon-o-list-bullet')->modalHeading(fn (array $arguments): string => $arguments['d'])
            ->modalContent(fn (array $arguments) => view('filament.pages.mail-dns', ['rows' => collect($this->m['domains'] ?? [])->firstWhere('domain', $arguments['d'])['dns'] ?? []]))
            ->modalSubmitAction(false)->modalCancelActionLabel('Kapat');
    }

    public function accountAddAction(): Action
    {
        return Action::make('accountAdd')->label('Adres ekle')->icon('heroicon-o-plus')->modalWidth('md')->modalSubmitActionLabel('Ekle')
            ->schema(fn (array $arguments): array => [self::local('Adres', $arguments['d']), self::password()])
            ->action(fn (array $arguments, array $data) => $this->send('account-add', ['email' => $data['local'].'@'.$arguments['d'], 'password' => (string) ($data['password'] ?? '')], $this->saved(...)));
    }

    public function accountPasswordAction(): Action
    {
        return Action::make('accountPassword')->label('Şifre')->link()->color('gray')->icon('heroicon-o-key')->modalWidth('sm')->modalSubmitActionLabel('Değiştir')
            ->modalHeading(fn (array $arguments): string => $arguments['e'])->schema([self::password()])
            ->action(fn (array $arguments, array $data) => $this->send('account-password', ['email' => $arguments['e'], 'password' => (string) ($data['password'] ?? '')], $this->saved(...)));
    }

    public function probeAction(): Action
    {
        return Action::make('probe')->label('Dene')->link()->color('gray')->icon('heroicon-o-bolt')
            ->action(fn (array $arguments) => $this->send('probe', ['email' => $arguments['e']], fn (array $r) => Notification::make()->success()->title('Çalışıyor')
                ->body('Mail '.e((string) $r['seconds']).' saniyede geldi. DKIM imzası: '.($r['signed'] ? 'var' : 'yok'))->send()));
    }

    public function accountDeleteAction(): Action
    {
        return Action::make('accountDelete')->label('Sil')->link()->color('danger')->icon('heroicon-o-trash')->requiresConfirmation()
            ->modalHeading(fn (array $arguments): string => $arguments['e'].' silinsin mi?')->modalDescription('Eski mailler sunucuda kalır.')->modalSubmitActionLabel('Sil')
            ->action(fn (array $arguments) => $this->send('account-delete', ['email' => $arguments['e']]));
    }

    public function aliasAction(): Action
    {
        return Action::make('alias')->label('Yönlendirme ekle')->color('gray')->icon('heroicon-o-arrow-uturn-right')->modalWidth('md')->modalSubmitActionLabel('Kaydet')
            ->schema(fn (array $arguments): array => [self::local('Adres', $arguments['d']), TextInput::make('to')->label('Hedef')->required()->maxLength(2000)->placeholder('a@ornek.com, b@ornek.com')])
            ->action(fn (array $arguments, array $data) => $this->send('alias-set', ['email' => $data['local'].'@'.$arguments['d'], 'to' => $data['to']]));
    }

    public function aliasDeleteAction(): Action
    {
        return Action::make('aliasDelete')->label('Sil')->link()->color('danger')->icon('heroicon-o-trash')->requiresConfirmation()
            ->modalHeading(fn (array $arguments): string => $arguments['e'].' yönlendirmesi silinsin mi?')->modalSubmitActionLabel('Sil')
            ->action(fn (array $arguments) => $this->send('alias-delete', ['email' => $arguments['e']]));
    }

    public function outAction(): Action
    {
        $relay = fn (Get $get): bool => $get('mode') === 'relay';

        return Action::make('out')->label('Gönderim')->color('gray')->icon('heroicon-o-paper-airplane')->modalWidth('md')->modalSubmitActionLabel('Kaydet')
            ->fillForm(fn (): array => ['mode' => $this->m['out']['mode'] ?? 'off', 'host' => $this->m['out']['host'] ?? '', 'port' => (string) ($this->m['out']['port'] ?? 587), 'user' => $this->m['out']['user'] ?? ''])
            ->schema([
                Select::make('mode')->label('Dışarıya gönderim')->options(self::OUT)->required()->selectablePlaceholder(false)->live(),
                TextInput::make('host')->label('Sunucu')->visible($relay)->required(),
                Select::make('port')->label('Port')->options(['587' => '587', '2587' => '2587'])->visible($relay)->required()->selectablePlaceholder(false),
                TextInput::make('user')->label('Kullanıcı')->visible($relay)->required()->autocomplete('off'),
                TextInput::make('password')->label('Şifre')->password()->visible($relay)->autocomplete('new-password')->placeholder('Boş: değişmez'),
            ])->action(fn (array $data) => $this->send('out', $data));
    }
}
