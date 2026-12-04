<?php

namespace App\Filament\Pages;

use App\Support\MailGate;
use App\Support\Mailbox;
use BackedEnum;
use Filament\Forms\Components\Checkbox;
use Filament\Forms\Components\Select;
use Filament\Forms\Components\TextInput;
use Filament\Notifications\Notification;
use Filament\Pages\Page;
use Filament\Schemas\Components\Grid;
use Filament\Schemas\Schema;
use Illuminate\Support\Str;
use UnitEnum;

class MailAccounts extends Page
{
    protected static string | BackedEnum | null $navigationIcon = 'heroicon-o-at-symbol';

    protected static string | UnitEnum | null $navigationGroup = 'E-posta';

    protected static ?string $navigationLabel = 'Hesaplar';

    protected static ?string $title = 'E-posta Hesapları';

    protected static ?string $slug = 'eposta-hesaplar';

    protected static ?int $navigationSort = 21;

    protected string $view = 'filament.pages.mail-accounts';

    public bool $ready = false;

    public ?string $error = null;

    /** @var array<int, string> */
    public array $domains = [];

    /** @var array<int, string> */
    public array $users = [];

    /** @var array<int, string> */
    public array $protected = [];

    public string $filter = '';

    public ?array $data = [];

    public ?string $newPassword = null;

    public ?string $newAddress = null;

    public ?string $pwFor = null;

    public string $pwValue = '';

    public function mount(): void
    {
        $this->ready = MailGate::configured();
        if ($this->ready) {
            $this->load();
        }
        $this->form->fill(['domain' => $this->domains[0] ?? null, 'inbox' => true]);
    }

    public function load(): void
    {
        $this->error = null;
        try {
            $res = MailGate::call('list');
            $this->users = array_values((array) ($res['users'] ?? []));
            $this->domains = array_values((array) ($res['domains'] ?? []));
            $this->protected = array_values((array) ($res['protected'] ?? []));
        } catch (\Throwable $e) {
            $this->error = $e->getMessage();
        }
    }

    public function form(Schema $schema): Schema
    {
        return $schema
            ->components([
                Grid::make(3)->schema([
                    TextInput::make('local')
                        ->label('Ad')
                        ->required()
                        ->regex('/^[a-z0-9][a-z0-9._-]{0,62}$/')
                        ->validationMessages(['regex' => 'Küçük harf, rakam, nokta, tire.', 'required' => 'Ad gerekli.']),
                    Select::make('domain')
                        ->label('Alan adı')
                        ->options(fn () => array_combine($this->domains, $this->domains) ?: [])
                        ->required()
                        ->searchable(),
                    TextInput::make('password')
                        ->label('Şifre')
                        ->password()
                        ->revealable()
                        ->minLength(10)
                        ->placeholder('Boş: otomatik')
                        ->validationMessages(['min' => 'En az 10 karakter.']),
                ]),
                Checkbox::make('inbox')->label('Gelen kutusuna ekle'),
            ])
            ->statePath('data');
    }

    public function create(): void
    {
        $data = $this->form->getState();
        $password = (string) ($data['password'] ?? '');
        $generated = $password === '';
        if ($generated) {
            $password = Str::password(16, symbols: false);
        }
        try {
            $res = MailGate::call('create', ['local' => $data['local'], 'domain' => $data['domain'], 'password' => $password]);
            $address = (string) ($res['address'] ?? ($data['local'].'@'.$data['domain']));
            if (! empty($data['inbox'])) {
                Mailbox::save($address, $password);
            }
            $this->newAddress = $address;
            $this->newPassword = $generated ? $password : null;
            $this->form->fill(['domain' => $data['domain'], 'inbox' => true]);
            Notification::make()->success()->title($address.' açıldı')->send();
            $this->load();
        } catch (\Throwable $e) {
            Notification::make()->danger()->title('Hesap açılamadı')->body($e->getMessage())->send();
        }
    }

    public function delete(string $address): void
    {
        try {
            MailGate::call('delete', ['address' => $address]);
            Mailbox::forget($address);
            Notification::make()->success()->title($address.' silindi')->send();
            $this->load();
        } catch (\Throwable $e) {
            Notification::make()->danger()->title('Silinemedi')->body($e->getMessage())->send();
        }
    }

    public function startPassword(string $address): void
    {
        $this->pwFor = $address;
        $this->pwValue = '';
    }

    public function savePassword(): void
    {
        if (! $this->pwFor) {
            return;
        }
        $password = $this->pwValue !== '' ? $this->pwValue : Str::password(16, symbols: false);
        if (mb_strlen($password) < 10) {
            Notification::make()->danger()->title('En az 10 karakter')->send();

            return;
        }
        try {
            MailGate::call('password', ['address' => $this->pwFor, 'password' => $password]);
            if (array_key_exists($this->pwFor, Mailbox::boxes())) {
                Mailbox::save($this->pwFor, $password);
            }
            $this->newAddress = $this->pwFor;
            $this->newPassword = $this->pwValue === '' ? $password : null;
            Notification::make()->success()->title('Şifre değişti')->send();
            $this->pwFor = null;
            $this->pwValue = '';
        } catch (\Throwable $e) {
            Notification::make()->danger()->title('Şifre değişmedi')->body($e->getMessage())->send();
        }
    }

    /** @return array<int, string> */
    public function visibleUsers(): array
    {
        if ($this->filter === '') {
            return $this->users;
        }

        return array_values(array_filter($this->users, fn ($u) => str_ends_with($u, '@'.$this->filter)));
    }
}
