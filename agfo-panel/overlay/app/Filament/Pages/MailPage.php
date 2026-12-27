<?php

namespace App\Filament\Pages;

use App\Filament\Concerns\TailscaleOnly;
use App\Support\Motor;
use Filament\Actions\Action;
use Filament\Forms\Components\Select;
use Filament\Forms\Components\TextInput;
use Filament\Notifications\Notification;
use Filament\Pages\Page;
use Filament\Schemas\Components\Text;
use Filament\Schemas\Components\Utilities\Get;
use Illuminate\Support\Facades\Cache;
use Illuminate\Support\HtmlString;
use Livewire\Attributes\Locked;
use Poweradmin\Module\Agfo\Service\MailPlan;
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

    /** Kurulum ya da kaldirma suruyor. */
    #[Locked]
    public bool $wait = false;

    public function mount(): void
    {
        $this->load();
        $this->wait = ! empty($this->m['job']['busy']);
    }

    public function load(): void
    {
        try {
            $this->m = Motor::get('/mail');
            $this->error = '';
        } catch (RuntimeException $e) {
            $this->error = $e->getMessage();
        }
    }

    public function poll(): void
    {
        $this->load();
        $job = $this->m['job'] ?? [];
        if ($this->error !== '' || ! empty($job['busy'])) {
            return;
        }
        $this->wait = false;
        ($job['state'] ?? '') === 'completed'
            ? Notification::make()->success()->title(($job['name'] ?? 'İş').': tamam')->send()
            : Notification::make()->danger()->persistent()->title(($job['name'] ?? 'İş').' yapılamadı')->body(e($job['error'] ?? 'Bilinmeyen hata'))->send();
    }

    /** @param array<string, mixed> $data */
    private function start(string $path, array $data): void
    {
        try {
            Motor::post($path, $data);
            $this->wait = true;
        } catch (RuntimeException $e) {
            Notification::make()->danger()->title('Olmadı')->body(e($e->getMessage()))->send();
        }
    }

    public function installAction(): Action
    {
        return Action::make('install')->label('Mail kur')->icon('heroicon-o-envelope')->modalWidth('md')->modalSubmitActionLabel('Kur')
            ->fillForm(fn (): array => $this->m['suggest'] ?? [])
            ->schema([
                TextInput::make('host')->label('Mail sunucusu')->required()->maxLength(253)->autocomplete('off'),
                TextInput::make('webmail')->label('Webmail')->maxLength(253)->autocomplete('off'),
            ])->action(fn (array $data) => $this->start('/mail/install', $data));
    }

    public function removeAction(): Action
    {
        return Action::make('remove')->label('Maili kaldır')->color('danger')->outlined()->icon('heroicon-o-trash')->modalWidth('md')->modalSubmitActionLabel('Kaldır')
            ->modalHeading('Mail kaldırılsın mı?')->modalDescription('Önce yedeği alınır.')
            ->schema([TextInput::make('confirm')->label('Onay için mail sunucusunun adını yazın')->required()->autocomplete('off')])
            ->action(fn (array $data) => $this->start('/mail/remove', ['confirm' => trim($data['confirm'])]));
    }

    /** @return array<string, string> asil paneldeki secenekler; kendi sunucularimizin yerine bu sunucu */
    public static function providers(): array
    {
        require_once base_path('dc/autoload.php');

        return ['self' => 'Bu sunucu'] + array_filter(MailPlan::PROFILES, fn (string $k): bool => ! str_starts_with($k, 'self-'), ARRAY_FILTER_USE_KEY);
    }

    /** @return array<string, string> secilen saglayicinin istedigi bilgiler */
    private static function inputs(?string $provider, ?string $relay): array
    {
        return ($provider === 'self' ? [] : (MailPlan::INPUTS[$provider] ?? [])) + ($provider === 'none' ? [] : (MailPlan::RELAY_INPUTS[$relay ?? ''] ?? []));
    }

    /** Alan adinin simdiki kayitlariyla secilen kurulumun farki.
     * @param array<string, mixed> $data
     * @return array{here: bool, rows: array<int, array<string, mixed>>, records: array<int, array<string, mixed>>} */
    private function plan(string $d, array $data): array
    {
        static $zones = [];
        self::providers();
        $z = $zones[$d] ??= Motor::post('/mail/do', ['op' => 'zone', 'domain' => $d]);
        $records = array_values($z['records']);
        $now = $z['here'] ? MailPlan::zoneRecords($d, array_map(fn (array $r, int $i): array => ['id' => $i] + $r, $records, array_keys($records)))
            : Cache::remember('mail-dns:'.$d, 120, fn (): array => MailPlan::publicRecords($d));
        $self = $data['provider'] === 'self';
        $plan = new MailPlan(['netcup' => ['ip' => (string) $z['self']['ip'], 'mail_host' => (string) $z['self']['mx']]]);
        $in = $self ? ['dkim' => $z['self']['dkim']] : [];
        foreach (array_keys(self::inputs($data['provider'], $data['relay'] ?? '')) as $k) {
            $in[$k] = trim((string) ($data['in'][$k] ?? ''));
        }
        $want = $plan->desired($d, $self ? 'self-netcup' : $data['provider'], $in, $now, $data['provider'] === 'none' ? '' : (string) ($data['relay'] ?? ''));
        $want = array_values(array_filter($want, fn (array $r): bool => ! $self || ! preg_match('/^auto(config|discover)\\./', $r['name'])));

        return ['here' => (bool) $z['here'], 'rows' => $plan->diff($d, $want, $now), 'records' => $records];
    }

    private function preview(?string $d, array $data): ?HtmlString
    {
        if (! $d || empty($data['provider'])) {
            return null;
        }
        try {
            return new HtmlString(view('filament.pages.mail-plan', $this->plan($d, $data))->render());
        } catch (RuntimeException $e) {
            return new HtmlString(e($e->getMessage()));
        }
    }

    public function providerAction(): Action
    {
        return Action::make('provider')->label(fn (array $arguments): string => isset($arguments['d']) ? 'Sağlayıcı' : 'Alan adı ekle')->modalWidth('3xl')->modalSubmitActionLabel('Uygula')
            ->icon(fn (array $arguments): string => isset($arguments['d']) ? 'heroicon-o-adjustments-horizontal' : 'heroicon-o-plus')->color(fn (array $arguments): string => isset($arguments['d']) ? 'gray' : 'primary')
            ->modalHeading(fn (array $arguments): string => $arguments['d'] ?? 'Alan adı ekle')
            ->fillForm(function (array $arguments): array {
                $x = collect($this->m['domains'] ?? [])->firstWhere('domain', $arguments['d'] ?? '') ?? [];

                return ['provider' => $x['provider'] ?? 'self', 'relay' => $x['relay'] ?? ''];
            })
            ->schema(function (array $arguments): array {
                self::providers();
                $labels = [];
                foreach ([...array_values(MailPlan::INPUTS), ...array_values(MailPlan::RELAY_INPUTS)] as $set) {
                    foreach (array_keys($set) as $k) {
                        $labels[$k] = $k;
                    }
                }
                unset($labels['account']);
                $value = fn (Get $get): array => ['provider' => $get('provider'), 'relay' => $get('relay'), 'in' => (array) $get('in')];

                return [
                    ...(isset($arguments['d']) ? [] : [Select::make('domain')->label('Alan adı')->options(array_combine($this->m['free'], $this->m['free']))->required()->live()]),
                    Select::make('provider')->label('Mail nerede')->options(self::providers())->required()->selectablePlaceholder(false)->live(),
                    Select::make('relay')->label('Ek gönderim hizmeti')->options(MailPlan::RELAYS)->selectablePlaceholder(false)->live()->visible(fn (Get $get): bool => $get('provider') !== 'none'),
                    ...array_map(fn (string $k): TextInput => TextInput::make('in.'.$k)->maxLength(2000)->autocomplete('off')->live(onBlur: true)
                        ->label(fn (Get $get): string => self::inputs($get('provider'), $get('relay'))[$k] ?? $k)
                        ->visible(fn (Get $get): bool => isset(self::inputs($get('provider'), $get('relay'))[$k])), $labels),
                    Text::make(fn (Get $get): ?HtmlString => $this->preview($arguments['d'] ?? $get('domain'), $value($get))),
                ];
            })
            ->action(function (array $arguments, array $data): void {
                $d = $arguments['d'] ?? $data['domain'];
                try {
                    $p = $this->plan($d, $data);
                } catch (RuntimeException $e) {
                    Notification::make()->danger()->title('Olmadı')->body(e($e->getMessage()))->send();

                    return;
                }
                $drop = $add = [];
                foreach ($p['here'] ? $p['rows'] : [] as $r) {
                    if (in_array($r['action'], ['change', 'remove'], true)) {
                        foreach ($r['ids'] as $id) {
                            $drop[] = $p['records'][$id];
                        }
                    }
                    if (in_array($r['action'], ['change', 'add'], true)) {
                        $add[] = ['name' => $r['name'], 'type' => $r['type'], 'content' => $r['content'], 'prio' => $r['prio']];
                    }
                }
                $this->send('domain-set', ['domain' => $d, 'provider' => $data['provider'], 'relay' => (string) ($data['relay'] ?? ''), 'remove' => $drop, 'add' => $add],
                    function (array $r) use ($d, $p, $data): void {
                        Notification::make()->success()->title($d)->body($r['dns'] ? 'Kaydedildi, DNS yazıldı' : ($p['here'] ? 'Kaydedildi' : 'Kaydedildi. DNS kayıtları elle girilmeli.'))->send();
                        $x = collect(Motor::get('/mail')['domains'] ?? [])->firstWhere('domain', $d);
                        if ($p['here'] && $data['provider'] === 'self' && empty($x['own_host'])) { // mail.<alan adi> ve sertifikasi
                            $this->start('/mail/host', ['domain' => $d]);
                        }
                    });
            });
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
        $line = fn (string $k, string $v): string => $k.': <code style="user-select:all;word-break:break-all">'.e($v).'</code>';
        $rows = isset($r['password']) ? [$line('Şifre', $r['password']), 'Şifre bir daha gösterilmez.'] : [];
        foreach ($this->settings($r['email'], $r) as [$k, $v]) {
            $rows[] = $line($k, $v);
        }
        Notification::make()->success()->persistent()->title($r['email'])->body(implode('<br>', $rows) ?: 'Kaydedildi')->send();
    }

    /** Outlook ve telefon icin baglanti bilgileri.
     * @param array<string, mixed> $r
     * @return array<int, array{0: string, 1: string}> */
    private function settings(string $email, array $r): array
    {
        $c = $r['client'] ?? null;

        return $c ? [['Kullanıcı', $email], ['Gelen (IMAP)', $r['host'].' · '.$c['imap'].' · SSL/TLS'], ['Giden (SMTP)', $r['host'].' · '.$c['smtp'].' · STARTTLS']] : [];
    }

    public function setupAction(): Action
    {
        return Action::make('setup')->label('Kurulum')->link()->color('gray')->icon('heroicon-o-device-phone-mobile')->modalWidth('md')
            ->modalHeading(fn (array $arguments): string => $arguments['e'])
            ->modalContent(fn (array $arguments) => view('filament.pages.mail-setup', ['rows' => $this->settings($arguments['e'], ['host' => collect($this->m['domains'] ?? [])->firstWhere('domain', explode('@', $arguments['e'])[1] ?? '')['host'] ?? ''] + $this->m)]))
            ->modalSubmitAction(false)->modalCancelActionLabel('Kapat');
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

    public function domainRemoveAction(): Action
    {
        return Action::make('domainRemove')->label('Listeden çıkar')->link()->color('danger')->requiresConfirmation()
            ->modalHeading(fn (array $arguments): string => $arguments['d'].' listeden çıkarılsın mı?')->modalDescription('DNS kayıtları değişmez.')->modalSubmitActionLabel('Çıkar')
            ->action(fn (array $arguments) => $this->send('domain-remove', ['domain' => $arguments['d']]));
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
