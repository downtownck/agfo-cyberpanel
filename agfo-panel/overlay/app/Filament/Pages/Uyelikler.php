<?php

namespace App\Filament\Pages;

use App\Filament\Concerns\TailscaleOnly;
use App\Support\WpEngine;
use BackedEnum;
use Filament\Actions\Action;
use Filament\Forms\Components\TagsInput;
use Filament\Forms\Components\TextInput;
use Filament\Notifications\Notification;
use Filament\Pages\Page;
use Illuminate\Support\Carbon;
use Livewire\Attributes\Locked;
use Livewire\Attributes\Url;
use Throwable;
use UnitEnum;

/** Kisi -> siteler -> o sitede izinli eklentiler. Yetkiyi site uygular; panel yalniz kurali gonderir. */
class Uyelikler extends Page
{
    use TailscaleOnly;

    protected static string|BackedEnum|null $navigationIcon = 'heroicon-o-user-group';

    protected static string|UnitEnum|null $navigationGroup = 'WordPress';

    protected static ?string $navigationLabel = 'Üyelikler';

    protected static ?string $title = 'Üyelikler';

    protected static ?string $slug = 'uyelikler';

    protected static ?int $navigationSort = 0;

    protected string $view = 'filament.pages.uyelikler';

    #[Url(as: 'k')]
    public string $person = '';

    #[Url(as: 's')]
    public string $site = '';

    /** @var array<int, string> */
    public array $plugins = [];

    /** @var array<int, string> */
    public array $features = [];

    public string $until = '';

    #[Locked]
    public string $error = '';

    /** Yalniz bu istekte. @var array<string, mixed>|null */
    private ?array $data = null;

    public function mount(): void
    {
        if (! isset($this->people()[$this->person])) {
            $this->person = '';
        }
        $this->fillForm();
    }

    /** @return array<string, mixed> */
    public function data(): array
    {
        if ($this->data === null) {
            try {
                $this->data = WpEngine::members();
                $this->error = implode(' · ', array_map(fn ($k, $v): string => $k.': '.$v, array_keys($this->data['errors'] ?? []), $this->data['errors'] ?? []));
            } catch (Throwable $e) {
                $this->error = $e->getMessage();
                $this->data = ['sites' => [], 'people' => [], 'owners' => [], 'locked' => [], 'main' => [], 'power' => [], 'features' => []];
            }
        }

        return $this->data;
    }

    /** @return array<string, array<string, mixed>> */
    public function people(): array
    {
        $p = $this->data()['people'] ?? [];
        uasort($p, fn (array $a, array $b): int => strcoll(mb_strtolower($a['name']), mb_strtolower($b['name'])));

        return $p;
    }

    /** @return array<string, mixed>|null Kisinin o sitedeki hesabi */
    public function account(string $domain): ?array
    {
        $mails = $this->mails();
        $row = collect($this->data()['sites'])->firstWhere('domain', $domain);
        foreach ($mails as $m) {
            foreach ($row['users'] ?? [] as $u) {
                if ($u['email'] === $m) {
                    return $u;
                }
            }
        }

        return null;
    }

    /** @return array<int, string> */
    private function mails(): array
    {
        return array_merge([$this->person], $this->people()[$this->person]['aliases'] ?? []);
    }

    /** @return array{0: string, 1: string} etiket, renk */
    public function state(array $row): array
    {
        $u = $this->account($row['domain']);
        $locked = $this->data()['locked'][$row['domain']] ?? null;
        $rule = $this->people()[$this->person]['sites'][$row['domain']] ?? [];

        return match (true) {
            ! empty($row['error']) => ['Okunamadı', 'danger'],
            $u && $u['rule'] && ! empty($rule['until']) && $rule['until'] < time() => ['Süresi doldu', 'warning'],
            $u && $u['rule'] => [count($u['rule']['plugins']).' eklenti', 'success'],
            $u && in_array('administrator', $u['roles'], true) => ['Yönetici', 'warning'],
            $locked !== null && ! array_intersect($locked, $this->mails()) => ['Kişisel', 'gray'],
            (bool) $u => ['Yetkisiz', 'gray'],
            default => ['Hesabı yok', 'gray'],
        };
    }

    public function isLocked(): bool
    {
        $l = $this->data()['locked'][$this->site] ?? null;

        return $l !== null && ! array_intersect($l, $this->mails());
    }

    public function selectPerson(string $email): void
    {
        $this->person = isset($this->people()[$email]) ? $email : '';
        $this->fillForm();
    }

    public function selectSite(string $domain): void
    {
        $this->site = $domain;
        $this->fillForm();
    }

    private function fillForm(): void
    {
        if ($this->person !== '' && ! collect($this->data()['sites'])->firstWhere('domain', $this->site)) {
            $this->site = (string) ($this->data()['sites'][0]['domain'] ?? '');
        }
        $r = $this->people()[$this->person]['sites'][$this->site] ?? [];
        $this->plugins = array_values($r['plugins'] ?? []);
        $this->features = array_values($r['features'] ?? []);
        $this->until = empty($r['until']) ? '' : Carbon::createFromTimestamp($r['until'], 'Europe/Istanbul')->format('Y-m-d');
    }

    /** @return array<int, array<string, mixed>> Ekrani olan eklentiler; yonetici gucu verenler ayri. */
    public function pluginRows(bool $power): array
    {
        $row = collect($this->data()['sites'])->firstWhere('domain', $this->site);
        $list = $this->data()['power'] ?? [];
        $out = array_filter($row['plugins'] ?? [], fn (array $p): bool => $p['screen'] && in_array($p['slug'], $list, true) === $power);
        usort($out, fn (array $a, array $b): int => strcasecmp($a['name'], $b['name']));

        return $out;
    }

    private function attempt(string $done, callable $do): void
    {
        try {
            $do();
            Notification::make()->success()->title($done)->send();
        } catch (Throwable $e) {
            Notification::make()->danger()->persistent()->title('Olmadı')->body(e($e->getMessage()))->send();
        }
        $this->data = null;
    }

    private function send(bool $on): void
    {
        $until = 0;
        if ($on && $this->until !== '') {
            $until = Carbon::createFromFormat('Y-m-d', $this->until, 'Europe/Istanbul')->endOfDay()->getTimestamp();
        }
        // Artik kurulu olmayan eklenti kuralda kalmaz.
        $known = array_column(array_merge($this->pluginRows(false), $this->pluginRows(true)), 'slug');
        WpEngine::memberDo('set', ['email' => $this->person, 'site' => $this->site, 'on' => $on,
            'plugins' => array_values(array_intersect($this->plugins, $known)), 'features' => array_values($this->features), 'until' => $until, 'confirm' => true]);
    }

    /** Yeni isaretlenen, yonetici gucu veren eklentiler. @return array<int, string> */
    private function newPower(): array
    {
        $had = $this->account($this->site)['rule']['plugins'] ?? [];
        $new = array_filter($this->pluginRows(true), fn (array $p): bool => in_array($p['slug'], $this->plugins, true) && ! in_array($p['slug'], $had, true));

        return array_values(array_column($new, 'name'));
    }

    private function isAdmin(): bool
    {
        $u = $this->account($this->site);

        return $u && ! $u['rule'] && in_array('administrator', $u['roles'], true);
    }

    public function saveAction(): Action
    {
        return Action::make('save')->label('Kaydet')->icon('heroicon-o-check')
            ->requiresConfirmation()->modalHidden(fn (): bool => ! $this->isAdmin() && ! $this->newPower())
            ->modalHeading(fn (): string => $this->isAdmin() ? $this->site.' yöneticiliği kaldırılsın mı?' : 'Güçlü eklenti açılsın mı?')
            ->modalDescription(fn (): string => trim(($this->isAdmin() ? 'Yalnız seçtiğiniz eklentiler açık kalır. ' : '').(($n = $this->newPower()) ? implode(', ', $n).' ile sitenin tamamı değiştirilebilir.' : '')))
            ->modalSubmitActionLabel('Kaydet')
            ->action(fn () => $this->attempt($this->site.' kaydedildi', fn () => $this->send(true)));
    }

    public function closeAction(): Action
    {
        return Action::make('close')->label('Siteyi kapat')->icon('heroicon-o-lock-closed')->color('danger')
            ->visible(fn (): bool => (bool) ($this->account($this->site)['rule'] ?? null) || $this->isAdmin())
            ->requiresConfirmation()->modalHeading(fn (): string => $this->site.' kapatılsın mı?')
            ->modalDescription('Hesap kalır, yönetim ekranı kapanır.')->modalSubmitActionLabel('Kapat')
            ->action(function (): void {
                $this->attempt($this->site.' kapatıldı', fn () => $this->send(false));
                $this->fillForm();
            });
    }

    public function undoAction(): Action
    {
        return Action::make('undo')->label('Yöneticiliği geri ver')->icon('heroicon-o-arrow-uturn-left')->color('gray')
            ->visible(fn (): bool => in_array('administrator', (array) ($this->account($this->site)['prev'] ?? []), true))
            ->requiresConfirmation()->modalHeading(fn (): string => $this->site.' için yöneticilik geri verilsin mi?')
            ->modalDescription('Kişi sitenin tamamını yönetir.')->modalSubmitActionLabel('Geri ver')
            ->action(function (): void {
                $this->attempt('Yöneticilik geri verildi', fn () => WpEngine::memberDo('undo', ['email' => $this->person, 'site' => $this->site]));
                $this->fillForm();
            });
    }

    public function linkAction(): Action
    {
        return Action::make('link')->label('Şifre bağlantısı')->icon('heroicon-o-key')->color('gray')
            ->visible(fn (): bool => (bool) ($this->account($this->site)['rule'] ?? null))
            ->requiresConfirmation()->modalHeading('Şifre bağlantısı alınsın mı?')
            ->modalDescription('Kişi bu bağlantıyla kendi şifresini belirler. 24 saat geçerlidir.')->modalSubmitActionLabel('Al')
            ->action(function (): void {
                try {
                    $url = WpEngine::memberDo('link', ['email' => $this->person, 'site' => $this->site])['url'];
                    Notification::make()->success()->persistent()->title('Kişiye gönderin')->body(e($url))->send();
                } catch (Throwable $e) {
                    Notification::make()->danger()->persistent()->title('Olmadı')->body(e($e->getMessage()))->send();
                }
            });
    }

    /** @return array{rows: array<int, array<string, mixed>>, error: string} */
    public function computers(): array
    {
        try {
            return WpEngine::computers();
        } catch (Throwable $e) {
            return ['rows' => [], 'error' => $e->getMessage()];
        }
    }

    public function blockAction(): Action
    {
        return Action::make('block')->label('Engelle')->color('danger')->size('sm')
            ->requiresConfirmation()->modalHeading(fn (array $arguments): string => ($arguments['name'] ?? '').' engellensin mi?')
            ->modalDescription('Bu bilgisayardan sitelere giriş yapılamaz.')->modalSubmitActionLabel('Engelle')
            ->action(fn (array $arguments) => $this->attempt('Engellendi', fn () => WpEngine::computerBlock((string) $arguments['id'], true)));
    }

    public function unblockAction(): Action
    {
        return Action::make('unblock')->label('İzin ver')->color('gray')->size('sm')
            ->action(fn (array $arguments) => $this->attempt('İzin verildi', fn () => WpEngine::computerBlock((string) $arguments['id'], false)));
    }

    /** @return array<int, mixed> */
    private function personFields(bool $new): array
    {
        return [
            TextInput::make('name')->label('Ad')->required()->maxLength(80),
            TextInput::make('email')->label('E-posta')->email()->required()->disabled(! $new),
            TagsInput::make('aliases')->label('Diğer e-postaları')->placeholder('E-posta yazıp Enter'),
        ];
    }

    public function editAction(): Action
    {
        return Action::make('edit')->label('Düzenle')->icon('heroicon-o-pencil-square')->color('gray')->size('sm')
            ->modalHeading('Kişi')->modalWidth('lg')->modalSubmitActionLabel('Kaydet')
            ->fillForm(fn (): array => ['name' => $this->people()[$this->person]['name'] ?? '', 'email' => $this->person, 'aliases' => $this->people()[$this->person]['aliases'] ?? []])
            ->schema(fn (): array => $this->personFields(false))
            ->action(fn (array $data) => $this->attempt('Kaydedildi', function () use ($data): void {
                WpEngine::memberDo('person', ['email' => $this->person, 'name' => $data['name'], 'aliases' => $data['aliases'] ?? []]);
                WpEngine::memberDo('refresh');
            }));
    }

    public function forgetAction(): Action
    {
        return Action::make('forget')->label('Listeden çıkar')->icon('heroicon-o-trash')->color('danger')->size('sm')
            ->requiresConfirmation()->modalHeading('Listeden çıkarılsın mı?')->modalDescription('Sitelerdeki hesapları silinmez.')->modalSubmitActionLabel('Çıkar')
            ->action(function (): void {
                $this->attempt('Listeden çıkarıldı', fn () => WpEngine::memberDo('forget', ['email' => $this->person]));
                if (! isset($this->people()[$this->person])) {
                    $this->person = '';
                }
            });
    }

    protected function getHeaderActions(): array
    {
        return [
            Action::make('add')->label('Kişi ekle')->icon('heroicon-o-user-plus')
                ->modalHeading('Kişi ekle')->modalWidth('lg')->modalSubmitActionLabel('Ekle')
                ->schema(fn (): array => $this->personFields(true))
                ->action(fn (array $data) => $this->attempt('Eklendi', function () use ($data): void {
                    $mail = mb_strtolower(trim($data['email']));
                    WpEngine::memberDo('person', ['new' => true, 'email' => $mail, 'name' => $data['name'], 'aliases' => $data['aliases'] ?? []]);
                    WpEngine::memberDo('refresh');
                    $this->data = null;
                    $this->selectPerson($mail);
                })),
            Action::make('refresh')->label('Yenile')->icon('heroicon-o-arrow-path')->color('gray')
                ->action(fn () => $this->attempt('Yenilendi', fn () => WpEngine::memberDo('refresh'))),
        ];
    }
}
