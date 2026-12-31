<?php

namespace App\Filament\Pages;

use App\Filament\Concerns\SiirIsi;
use App\Support\Siir\SiirMotor;
use BackedEnum;
use Filament\Forms\Components\Select;
use Filament\Forms\Components\Textarea;
use Filament\Forms\Components\TextInput;
use Filament\Notifications\Notification;
use Filament\Pages\Page;
use Filament\Schemas\Components\Grid;
use Filament\Schemas\Components\Utilities\Get;
use Filament\Schemas\Schema;
use UnitEnum;

class PoemGenerate extends Page
{
    use SiirIsi;

    private const OP = 'generate';

    protected static string | BackedEnum | null $navigationIcon = 'heroicon-o-sparkles';

    protected static string | UnitEnum | null $navigationGroup = 'Şiir';

    protected static ?string $navigationLabel = 'Fikirden Şiir';

    protected static ?string $title = 'Fikirden Şiir';

    protected static ?string $slug = 'siir-uret';

    protected static ?int $navigationSort = 11;

    protected string $view = 'filament.pages.poem-generate';

    public ?array $data = [];

    public bool $ready = false;

    public string $poem = '';

    public string $meta = '';

    public ?int $poemId = null;

    public function mount(): void
    {
        $this->ready = SiirMotor::ready();
        $this->form->fill(['vezin' => 'serbest', 'scheme' => 'auto', 'strictness' => 'slant', 'meter' => '', 'rhythm' => '']);
        if ($this->ready && $this->jobId) {
            $this->tick();
        }
    }

    public function form(Schema $schema): Schema
    {
        return $schema
            ->components([
                Textarea::make('idea')
                    ->label('Fikir')
                    ->rows(8)
                    ->maxLength(20000)
                    ->required()
                    ->validationMessages(['required' => 'Önce fikir girin.']),
                Grid::make(3)->schema([
                    Select::make('vezin')
                        ->label('Vezin')
                        ->options(['serbest' => 'Serbest', 'hece' => 'Hece', 'aruz' => 'Aruz'])
                        ->live()
                        ->required(),
                    Select::make('meter')
                        ->label('Hece ölçüsü')
                        ->options(['' => 'Yok', '7' => '7', '8' => '8', '11' => '11', '14' => '14'])
                        ->visible(fn (Get $get): bool => $get('vezin') !== 'aruz'),
                    Select::make('aruz_pattern')
                        ->label('Aruz kalıbı')
                        ->options([
                            'failatun3' => 'Fâilâtün Fâilâtün Fâilün',
                            'failatun4' => 'Fâilâtün ×4',
                            'feilatun3' => 'Feilâtün Feilâtün Feilün',
                            'mefailun4' => 'Mefâîlün ×4',
                            'mefailun2f' => 'Mefâîlün Mefâîlün Feûlün',
                            'mefulu4' => "Mef'ûlü Mefâîlü Mefâîlü Feûlün",
                        ])
                        ->visible(fn (Get $get): bool => $get('vezin') === 'aruz'),
                    Select::make('scheme')
                        ->label('Kafiye')
                        ->options([
                            'auto' => 'Otomatik', 'aabb' => 'AABB', 'abab' => 'ABAB', 'abba' => 'ABBA',
                            'aaba' => 'AABA', 'aaaa' => 'AAAA', 'gazel' => 'Gazel', 'kosma' => 'Koşma', 'serbest' => 'Serbest',
                        ])
                        ->required(),
                    Select::make('strictness')
                        ->label('Kafiye sıkılığı')
                        ->options(['slant' => 'Yarım', 'half' => 'Orta', 'full' => 'Tam'])
                        ->required(),
                    Select::make('rhythm')
                        ->label('Usul')
                        ->options(array_merge(['' => 'Yok'], array_combine(
                            ['2/4', '3/4', '4/4', '5/8', '6/8', '7/8', '9/8', '12/8'],
                            ['2/4', '3/4', '4/4', '5/8', '6/8', '7/8', '9/8', '12/8']
                        ))),
                    TextInput::make('poem_id')
                        ->label('Arşiv no')
                        ->numeric()
                        ->placeholder('Yeni şiir'),
                ]),
            ])
            ->statePath('data');
    }

    public function generate(): void
    {
        $data = $this->form->getState();
        $payload = array_filter([
            'idea' => (string) $data['idea'],
            'vezin' => (string) ($data['vezin'] ?? 'serbest'),
            'meter' => (string) ($data['meter'] ?? ''),
            'aruz_pattern' => (string) ($data['aruz_pattern'] ?? ''),
            'scheme' => (string) ($data['scheme'] ?? 'auto'),
            'strictness' => (string) ($data['strictness'] ?? 'slant'),
            'rhythm' => (string) ($data['rhythm'] ?? ''),
            'poem_id' => (string) ($data['poem_id'] ?? ''),
        ], fn ($v) => $v !== '');
        $this->poem = '';
        $this->begin(self::OP, $payload);
    }

    /** @param  array<string, mixed>  $res */
    private function finish(array $res): void
    {
        $this->poem = (string) ($res['poem'] ?? '');
        $archive = (array) ($res['archive'] ?? []);
        $this->poemId = ! empty($archive['saved']) ? (int) $archive['poem_id'] : null;
        $parts = [];
        if ($this->poemId) {
            $parts[] = 'Arşiv #'.$this->poemId.' · v'.(int) ($archive['version_no'] ?? 0);
        } else {
            $parts[] = 'Taslak (arşive alınmadı)';
        }
        $meter = (array) ($res['meter'] ?? []);
        if (! empty($meter['target'])) {
            $parts[] = 'Ölçü '.$meter['target'].' · sapma '.count((array) ($meter['violations'] ?? []));
        }
        $quality = $res['generation_review']['status'] ?? null;
        if ($quality) {
            $parts[] = 'Denetim: '.($quality === 'passed' ? 'geçti' : 'gözden geçirilmeli');
        }
        $this->meta = implode(' · ', $parts);
    }
}
