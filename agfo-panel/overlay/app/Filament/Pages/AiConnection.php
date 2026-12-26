<?php

namespace App\Filament\Pages;

use App\Support\AiManager;
use App\Support\Settings;
use BackedEnum;
use Filament\Forms\Components\TextInput;
use Filament\Notifications\Notification;
use Filament\Pages\Page;
use Filament\Schemas\Schema;
use UnitEnum;

class AiConnection extends Page
{
    protected static string | BackedEnum | null $navigationIcon = 'heroicon-o-link';

    protected static string | UnitEnum | null $navigationGroup = 'AI';

    protected static ?string $navigationLabel = 'AI Bağlantısı';

    protected static ?string $title = 'AI Bağlantısı';

    protected static ?string $slug = 'ai-baglanti';

    protected static bool $shouldRegisterNavigation = false; // AI Test Merkezi icinden acilir

    protected static ?int $navigationSort = 2;

    protected string $view = 'filament.pages.ai-connection';

    public ?array $data = [];

    /** @var array<string, mixed>|null */
    public ?array $status = null;

    public ?string $error = null;

    public bool $hasToken = false;

    public function mount(): void
    {
        $this->hasToken = Settings::has(AiManager::TOKEN_KEY);
        $this->form->fill(['url' => Settings::get(AiManager::URL_KEY, 'https://'), 'token' => '']);
        if (AiManager::configured()) {
            $this->check(false);
        }
    }

    public function form(Schema $schema): Schema
    {
        return $schema
            ->components([
                TextInput::make('url')
                    ->label('AI Manager sitesi')
                    ->url()
                    ->required()
                    ->validationMessages(['url' => 'Geçerli bir adres girin.', 'required' => 'Site adresi gerekli.'])
                    ->placeholder('https://agfocert.com'),
                TextInput::make('token')
                    ->label('Bağlantı anahtarı')
                    ->password()
                    ->revealable()
                    ->autocomplete('off')
                    ->placeholder(fn () => $this->hasToken ? 'Kayıtlı' : 'agfoed.…')
                    ->required(fn () => ! $this->hasToken)
                    ->regex(AiManager::TOKEN_RE)
                    ->validationMessages(['regex' => 'Anahtar agfoed. ile başlamalı.', 'required' => 'Bağlantı anahtarı gerekli.']),
            ])
            ->statePath('data');
    }

    public function save(): void
    {
        $data = $this->form->getState();
        Settings::put(AiManager::URL_KEY, rtrim((string) $data['url'], '/'));
        if (! empty($data['token'])) {
            Settings::putSecret(AiManager::TOKEN_KEY, trim((string) $data['token']));
            $this->hasToken = true;
        }
        $this->form->fill(['url' => Settings::get(AiManager::URL_KEY), 'token' => '']);
        Notification::make()->success()->title('Kaydedildi')->send();
        $this->check();
    }

    public function check(bool $notify = true): void
    {
        $this->error = null;
        $this->status = null;
        try {
            $info = AiManager::info(true);
            $this->status = [
                'Eklenti' => 'AI Manager '.($info['plugin_version'] ?? '?'),
                'Kullanıcı' => (string) ($info['user'] ?? ''),
                'Metin' => ! empty($info['text_ready'])
                    ? trim(($info['text_provider'] ?? '').' · '.($info['text_model'] ?? ''), ' ·')
                    : 'Hazır değil',
                'Çeviri' => ! empty($info['translation_ready'])
                    ? trim(($info['translation_provider'] ?? '').' · '.($info['translation_model'] ?? ''), ' ·')
                    : 'Hazır değil',
                'Şablon' => (string) count((array) ($info['templates'] ?? [])),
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
        $url = AiManager::url();

        return $url !== '' ? $url.'/wp-admin/admin.php?page=agfo-ai-editor' : null;
    }
}
