<?php

namespace App\Filament\Pages;

use App\Support\PoemTranslator;
use App\Support\Settings;
use BackedEnum;
use Filament\Forms\Components\TextInput;
use Filament\Notifications\Notification;
use Filament\Pages\Page;
use Filament\Schemas\Schema;
use UnitEnum;

class PoemConnection extends Page
{
    protected static string | BackedEnum | null $navigationIcon = 'heroicon-o-link';

    protected static string | UnitEnum | null $navigationGroup = 'Şiir';

    protected static ?string $navigationLabel = 'Şiir Bağlantısı';

    protected static ?string $title = 'Şiir Bağlantısı';

    protected static ?string $slug = 'siir-baglanti';

    protected static ?int $navigationSort = 14;

    protected string $view = 'filament.pages.poem-connection';

    public ?array $data = [];

    /** @var array<string, mixed>|null */
    public ?array $status = null;

    public ?string $error = null;

    public bool $hasToken = false;

    public function mount(): void
    {
        $this->hasToken = Settings::has(PoemTranslator::TOKEN_KEY);
        $this->form->fill(['url' => Settings::get(PoemTranslator::URL_KEY, 'https://cemalkara.com'), 'token' => '']);
        if (PoemTranslator::configured()) {
            $this->check(false);
        }
    }

    public function form(Schema $schema): Schema
    {
        return $schema
            ->components([
                TextInput::make('url')
                    ->label('Poem Translator sitesi')
                    ->url()
                    ->required()
                    ->validationMessages(['url' => 'Geçerli bir adres girin.', 'required' => 'Site adresi gerekli.']),
                TextInput::make('token')
                    ->label('API anahtarı')
                    ->password()
                    ->revealable()
                    ->autocomplete('off')
                    ->placeholder(fn () => $this->hasToken ? 'Kayıtlı' : 'ptr2.…')
                    ->required(fn () => ! $this->hasToken)
                    ->regex(PoemTranslator::TOKEN_RE)
                    ->validationMessages(['regex' => 'Anahtar ptr2. ile başlamalı.', 'required' => 'API anahtarı gerekli.']),
            ])
            ->statePath('data');
    }

    public function save(): void
    {
        $data = $this->form->getState();
        Settings::put(PoemTranslator::URL_KEY, rtrim((string) $data['url'], '/'));
        if (! empty($data['token'])) {
            Settings::putSecret(PoemTranslator::TOKEN_KEY, trim((string) $data['token']));
            $this->hasToken = true;
        }
        $this->form->fill(['url' => Settings::get(PoemTranslator::URL_KEY), 'token' => '']);
        Notification::make()->success()->title('Kaydedildi')->send();
        $this->check();
    }

    public function check(bool $notify = true): void
    {
        $this->error = null;
        $this->status = null;
        try {
            $info = PoemTranslator::ping();
            $this->status = [
                'Eklenti' => 'Poem Translator '.($info['version'] ?? '?'),
                'Profil' => (string) ($info['profile'] ?? ''),
                'İşlem' => (string) count((array) ($info['ops'] ?? [])),
            ];
            if ($notify) {
                Notification::make()->success()->title('Bağlantı çalışıyor')->send();
            }
        } catch (\Throwable $e) {
            $this->error = $e->getMessage();
            if ($notify) {
                Notification::make()->danger()->title('Bağlantı kurulamadı')->body($e->getMessage())->send();
            }
        }
    }

    public function tokenPageUrl(): ?string
    {
        $url = PoemTranslator::url();

        return $url !== '' ? $url.'/wp-admin/admin.php?page=agfo-poem-translator' : null;
    }
}
