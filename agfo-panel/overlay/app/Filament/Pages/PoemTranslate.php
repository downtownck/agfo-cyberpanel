<?php

namespace App\Filament\Pages;

use App\Support\PoemTranslator;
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
        $this->ready = PoemTranslator::configured();
        $this->form->fill(['src_lang' => 'Türkçe', 'tgt_lang' => 'English']);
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
                    Select::make('src_lang')->label('Kaynak dil')->options(PoemTranslator::languageOptions())->required(),
                    Select::make('tgt_lang')->label('Hedef dil')->options(PoemTranslator::languageOptions())->required(),
                ]),
            ])
            ->statePath('data');
    }

    public function translate(): void
    {
        $data = $this->form->getState();
        try {
            $res = PoemTranslator::call('translate', [
                'poem' => (string) $data['poem'],
                'src_lang' => (string) $data['src_lang'],
                'tgt_lang' => (string) $data['tgt_lang'],
            ], 280);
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
        } catch (\Throwable $e) {
            Notification::make()->danger()->title('Çeviri yapılamadı')->body($e->getMessage())->send();
        }
    }

    public function translationText(): string
    {
        return implode("\n", array_column($this->pairs, 't'));
    }
}
