<?php

namespace App\Filament\Pages;

use App\Filament\Concerns\SiirIsi;
use App\Support\Siir\SiirMotor;
use BackedEnum;
use Filament\Forms\Components\Select;
use Filament\Forms\Components\Textarea;
use Filament\Notifications\Notification;
use Filament\Pages\Page;
use Filament\Schemas\Components\Grid;
use Filament\Schemas\Schema;
use UnitEnum;

class PoemTranslate extends Page
{
    use SiirIsi;

    private const OP = 'translate';

    private const LANGUAGES = [
        'Türkçe', 'English', 'Deutsch', 'Français', 'Español',
        'Italiano', 'Português', 'العربية', 'فارسی', 'Русский',
        'Ελληνικά', '日本語',
    ];

    protected static string | BackedEnum | null $navigationIcon = 'heroicon-o-language';

    protected static string | UnitEnum | null $navigationGroup = 'Şiir';

    protected static ?string $navigationLabel = 'Çeviri';

    protected static ?string $title = 'Şiir Çevirisi';

    protected static ?string $slug = 'siir-ceviri';

    protected static ?int $navigationSort = 12;

    protected string $view = 'filament.pages.poem-translate';

    public ?array $data = [];

    public bool $ready = false;

    /** @var array<int, array{s: string, t: string}> */
    public array $pairs = [];

    public string $meta = '';

    public function mount(): void
    {
        $this->ready = SiirMotor::ready();
        $this->form->fill(['src_lang' => 'Türkçe', 'tgt_lang' => 'English']);
        if ($this->ready && $this->jobId) {
            $this->tick();
        }
    }

    public function form(Schema $schema): Schema
    {
        return $schema
            ->components([
                Textarea::make('poem')
                    ->label('Şiir')
                    ->rows(12)
                    ->maxLength(20000)
                    ->required()
                    ->validationMessages(['required' => 'Şiir metni gerekli.']),
                Grid::make(2)->schema([
                    Select::make('src_lang')->label('Kaynak dil')->options(array_combine(self::LANGUAGES, self::LANGUAGES))->required(),
                    Select::make('tgt_lang')->label('Hedef dil')->options(array_combine(self::LANGUAGES, self::LANGUAGES))->required(),
                ]),
            ])
            ->statePath('data');
    }

    public function translate(): void
    {
        $data = $this->form->getState();
        $this->pairs = [];
        $this->begin(self::OP, [
            'poem' => (string) $data['poem'],
            'src_lang' => (string) $data['src_lang'],
            'tgt_lang' => (string) $data['tgt_lang'],
        ]);
    }

    /** @param  array<string, mixed>  $res */
    private function finish(array $res): void
    {
        $this->pairs = [];
        foreach ((array) ($res['lines'] ?? []) as $line) {
            $s = [];
            $t = [];
            foreach ((array) ($line['pairs'] ?? []) as $p) {
                $s[] = (string) ($p['s'] ?? '');
                $t[] = (string) ($p['t'] ?? '');
            }
            $this->pairs[] = ['s' => trim(implode(' ', $s)), 't' => trim(implode(' ', $t))];
        }
        $parts = [];
        if (! empty($res['rhyme_scheme']) && $res['rhyme_scheme'] !== '—') {
            $parts[] = 'Kafiye '.$res['rhyme_scheme'];
        }
        $meter = (array) ($res['meter'] ?? []);
        if (! empty($meter['target'])) {
            $parts[] = 'Ölçü '.$meter['target'].' · sapma '.count((array) ($meter['violations'] ?? []));
        }
        $this->meta = implode(' · ', $parts);
    }

    public function translationText(): string
    {
        return implode("\n", array_column($this->pairs, 't'));
    }
}
