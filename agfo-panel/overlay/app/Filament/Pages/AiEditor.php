<?php

namespace App\Filament\Pages;

use App\Filament\Concerns\TailscaleOnly;
use App\Http\Controllers\AiTextController;
use App\Support\AiClient;
use App\Support\AiKeys;
use App\Support\AiTexts;
use BackedEnum;
use Filament\Forms\Components\Checkbox;
use Filament\Forms\Components\Select;
use Filament\Forms\Components\Textarea;
use Filament\Forms\Components\TextInput;
use Filament\Notifications\Notification;
use Filament\Pages\Page;
use Filament\Schemas\Components\Grid;
use Filament\Schemas\Schema;
use Illuminate\Support\Facades\Cache;
use Illuminate\Support\Str;
use Livewire\Attributes\Locked;
use UnitEnum;

class AiEditor extends Page
{
    use TailscaleOnly;

    protected static string|BackedEnum|null $navigationIcon = 'heroicon-o-pencil-square';

    protected static string|UnitEnum|null $navigationGroup = 'AI';

    protected static ?string $title = 'AI Test Merkezi';

    protected static ?string $slug = 'ai-editor';

    protected static bool $shouldRegisterNavigation = false; // AI Test Merkezi icinden acilir

    protected string $view = 'filament.pages.ai-editor';

    public ?array $data = [];

    public ?array $chatData = [];

    #[Locked]
    public bool $ready = false;

    #[Locked]
    public string $result = '';

    #[Locked]
    public string $resultMeta = '';

    /** @var array<int, array{role: string, content: string}> */
    #[Locked]
    public array $messages = [];

    public function mount(): void
    {
        $this->ready = AiTexts::options() !== [] && AiClient::ready();
        $this->form->fill(['template' => array_key_first(AiTexts::options()), 'language' => 'Türkçe', 'tone' => 'Doğal ve dengeli', 'length' => 'Benzer uzunluk', 'agfo' => true]);
        $this->chatForm->fill();
    }

    public function form(Schema $schema): Schema
    {
        $same = fn (array $v): array => array_combine($v, $v);

        return $schema->statePath('data')->components([
            Textarea::make('source')->label('Metin')->rows(14)->maxLength(60000)->required(),
            Grid::make(3)->schema([
                Select::make('template')->label('İşlem')->options(AiTexts::options())->required(),
                Select::make('language')->label('Dil')->options($same(['Türkçe', 'English', 'Español', 'Deutsch', 'Français', 'العربية']))->required(),
                Select::make('length')->label('Uzunluk')->options($same(['Benzer uzunluk', 'Daha kısa', 'Daha uzun']))->required(),
                TextInput::make('tone')->label('Ton')->maxLength(120),
                self::modelField('model')->placeholder('Varsayılan · '.Str::after(AiClient::defaultModel(), '|')),
                TextInput::make('extra')->label('Ek talimat')->maxLength(4000),
            ]),
            Checkbox::make('agfo')->label('AGFO sitesi kuralları (danışmanlık ifadesi yok)'),
        ]);
    }

    public static function modelField(string $name): Select
    {
        $label = fn (string $v): string => (AiKeys::PROVIDERS[strtok($v, '|')] ?? '').' · '.Str::after($v, '|');

        return Select::make($name)->label('Model')->searchable()->searchPrompt('Model adı yazın')
            ->getSearchResultsUsing(function (string $search) use ($label): array {
                $out = [];
                foreach (AiClient::models()['models'] as $m) {
                    if (count($out) < 40 && Str::contains($m['l'].' '.$m['m'], explode(' ', trim($search)), true)) {
                        $out[$m['p'].'|'.$m['m']] = $label($m['p'].'|'.$m['m']);
                    }
                }

                return $out;
            })
            ->getOptionLabelUsing(fn (?string $value): ?string => $value ? $label($value) : null)
            ->rule(fn (): \Closure => function (string $attribute, mixed $value, \Closure $fail): void {
                if ($value && ! in_array($value, array_map(fn (array $m): string => $m['p'].'|'.$m['m'], AiClient::models()['models']), true)) {
                    $fail('Bu model artık yok.');
                }
            });
    }

    public function chatForm(Schema $schema): Schema
    {
        return $schema->statePath('chatData')->components([Textarea::make('question')->label('Soru')->rows(3)->maxLength(4000)->required()]);
    }

    /** Isi hazirlar; calistirma ayri istekte yapilir ki sayfa zaman asimina dusmesin. */
    public function prepare(string $kind): string
    {
        $model = AiClient::defaultModel();
        if ($kind === 'sohbet') {
            $this->messages[] = ['role' => 'user', 'content' => trim((string) $this->chatForm->getState()['question'])];
            $job = AiTexts::chat(array_slice($this->messages, -13), mb_substr((string) ($this->data['source'] ?? ''), 0, 60000));
            $this->chatForm->fill();
        } else {
            $data = $this->form->getState();
            $job = AiTexts::edit($data);
            $model = ($data['model'] ?? '') ?: $model;
        }
        $id = Str::random(32);
        Cache::put(AiTextController::key($id), $job + ['model' => $model, 'user' => auth()->id()], 120);

        return $id;
    }

    public function finish(string $kind, string $id): void
    {
        $r = Cache::pull(AiTextController::key(mb_substr($id, 0, 32)).':son');
        if (! is_array($r) || $r['user'] !== auth()->id() || isset($r['error'])) {
            if ($kind === 'sohbet' && ($q = array_pop($this->messages))) {
                $this->chatForm->fill(['question' => $q['content']]);
            }
            Notification::make()->danger()->title('Yanıt alınamadı')->body(e($r['error'] ?? 'Bağlantı kesildi.'))->send();

            return;
        }
        if ($kind === 'sohbet') {
            $this->messages[] = ['role' => 'assistant', 'content' => $r['text']];
        } else {
            $this->result = $r['text'];
            $this->resultMeta = $r['model'];
        }
        if ($r['cut']) {
            Notification::make()->warning()->title('Yanıt yarım kaldı')->body('Metni bölerek yeniden deneyin.')->send();
        }
    }

    public function useResult(): void
    {
        if ($this->result !== '') {
            $this->data['source'] = $this->result;
            $this->result = $this->resultMeta = '';
        }
    }

    public function clearChat(): void
    {
        $this->messages = [];
    }
}
