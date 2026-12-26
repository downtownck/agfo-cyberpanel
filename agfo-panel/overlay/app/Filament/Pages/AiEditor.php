<?php

namespace App\Filament\Pages;

use App\Support\AiManager;
use BackedEnum;
use Filament\Actions\Action;
use Filament\Forms\Components\Select;
use Filament\Forms\Components\Textarea;
use Filament\Forms\Components\TextInput;
use Filament\Notifications\Notification;
use Filament\Pages\Page;
use Filament\Schemas\Components\Grid;
use Filament\Schemas\Components\Utilities\Get;
use Filament\Schemas\Schema;
use UnitEnum;

class AiEditor extends Page
{
    protected static string | BackedEnum | null $navigationIcon = 'heroicon-o-pencil-square';

    protected static string | UnitEnum | null $navigationGroup = 'AI';

    protected static ?string $navigationLabel = 'AI Editör';

    protected static ?string $title = 'AI Test Merkezi';

    protected static ?string $slug = 'ai-editor';

    protected static bool $shouldRegisterNavigation = false; // AI Test Merkezi icinden acilir

    protected static ?int $navigationSort = 1;

    protected string $view = 'filament.pages.ai-editor';

    public ?array $data = [];

    public ?array $chatData = [];

    /** @var array<string, string> */
    public array $templates = [];

    /** @var array<string, string> */
    public array $templateCategories = [];

    /** @var array<string, string> */
    public array $models = [];

    public bool $ready = false;

    public ?string $loadError = null;

    public string $result = '';

    public string $resultMeta = '';

    /** @var array<int, array{role: string, content: string}> */
    public array $messages = [];

    public function mount(): void
    {
        $this->ready = AiManager::configured();
        if ($this->ready) {
            try {
                $info = AiManager::info();
                foreach ((array) ($info['templates'] ?? []) as $key => $row) {
                    $this->templates[(string) $key] = (string) ($row['label'] ?? $key);
                    $this->templateCategories[(string) $key] = (string) ($row['category'] ?? '');
                }
                $list = AiManager::models();
                foreach ((array) ($list['models'] ?? []) as $m) {
                    $id = $m['provider'].'|'.$m['model'];
                    $this->models[$id] = ($m['provider_label'] ?? $m['provider']).' · '.$m['model'];
                }
            } catch (\Throwable $e) {
                $this->loadError = $e->getMessage();
            }
        }
        $this->form->fill([
            'template' => array_key_exists('rewrite_balanced', $this->templates) ? 'rewrite_balanced' : array_key_first($this->templates),
            'language' => 'Türkçe',
            'tone' => 'Doğal ve dengeli',
            'length' => 'Benzer uzunluk',
        ]);
        $this->chatForm->fill();
    }

    public function form(Schema $schema): Schema
    {
        return $schema
            ->components([
                Textarea::make('source')
                    ->label('Metin')
                    ->rows(14)
                    ->maxLength(60000)
                    ->required(),
                Grid::make(3)->schema([
                    Select::make('template')
                        ->label('İşlem')
                        ->options(fn () => $this->templates)
                        ->live()
                        ->required(),
                    Select::make('language')
                        ->label('Dil')
                        ->options(array_combine(
                            ['Türkçe', 'English', 'Español', 'Deutsch', 'Français', 'العربية'],
                            ['Türkçe', 'English', 'Español', 'Deutsch', 'Français', 'العربية']
                        ))
                        ->required(),
                    Select::make('length')
                        ->label('Uzunluk')
                        ->options(array_combine(
                            ['Benzer uzunluk', 'Daha kısa', 'Daha uzun'],
                            ['Benzer uzunluk', 'Daha kısa', 'Daha uzun']
                        ))
                        ->required(),
                    TextInput::make('tone')
                        ->label('Ton')
                        ->maxLength(120),
                    Select::make('model')
                        ->label('Çeviri modeli')
                        ->visible(fn (Get $get): bool => $this->isTranslation((string) $get('template')))
                        ->options(fn () => $this->models)
                        ->placeholder('AI Manager varsayılanı')
                        ->searchable(),
                    TextInput::make('extra')
                        ->label('Ek talimat')
                        ->maxLength(4000),
                ]),
            ])
            ->statePath('data');
    }

    public function chatForm(Schema $schema): Schema
    {
        return $schema
            ->components([
                Textarea::make('question')
                    ->label('Soru')
                    ->rows(3)
                    ->maxLength(4000)
                    ->required(),
            ])
            ->statePath('chatData');
    }

    public function transform(): void
    {
        $data = $this->form->getState();
        try {
            $res = AiManager::transform([
                'source_text' => (string) $data['source'],
                'format' => 'markdown',
                'template' => (string) $data['template'],
                'language' => (string) $data['language'],
                'tone' => (string) ($data['tone'] ?? ''),
                'length' => (string) $data['length'],
                'extra' => (string) ($data['extra'] ?? ''),
                'model' => $this->isTranslation((string) $data['template']) ? (string) ($data['model'] ?? '') : '',
                'preserve_facts' => true,
            ]);
            $this->result = trim((string) ($res['text'] ?? $res['plain_text'] ?? strip_tags((string) ($res['html'] ?? ''))));
            $this->resultMeta = trim(($res['provider'] ?? '').' · '.($res['model'] ?? ''), ' ·');
            if ($this->result === '') {
                throw new \RuntimeException('AI boş sonuç döndürdü.');
            }
        } catch (\Throwable $e) {
            Notification::make()->danger()->title('Dönüştürülemedi')->body($e->getMessage())->send();
        }
    }

    /** AI Manager seçilen modeli yalnızca çeviri işlemlerinde kullanır. */
    public function isTranslation(string $template): bool
    {
        return ($this->templateCategories[$template] ?? '') === 'language';
    }

    public function useResult(): void
    {
        if ($this->result === '') {
            return;
        }
        $this->data['source'] = $this->result;
        $this->result = '';
        $this->resultMeta = '';
    }

    public function ask(): void
    {
        $question = trim((string) ($this->chatForm->getState()['question'] ?? ''));
        if ($question === '') {
            return;
        }
        $turns = array_slice($this->messages, -38);
        $turns[] = ['role' => 'user', 'content' => $question];
        try {
            $res = AiManager::chat([
                'messages' => $turns,
                'document' => (string) ($this->data['source'] ?? ''),
                'profile' => 'editor',
                'max_output_tokens' => 2400,
            ]);
            $answer = trim((string) ($res['text'] ?? ''));
            if ($answer === '') {
                throw new \RuntimeException('AI boş yanıt döndürdü.');
            }
            $this->messages = array_merge($turns, [['role' => 'assistant', 'content' => $answer]]);
            $this->chatForm->fill();
        } catch (\Throwable $e) {
            Notification::make()->danger()->title('Yanıt alınamadı')->body($e->getMessage())->send();
        }
    }

    protected function getHeaderActions(): array
    {
        return [Action::make('link')->label('Bağlantı')->icon('heroicon-o-link')->color('gray')->url(AiConnection::getUrl())];
    }

    public function clearChat(): void
    {
        $this->messages = [];
    }
}
