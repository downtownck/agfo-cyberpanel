<?php

namespace App\Filament\Pages;

use App\Filament\Concerns\StartsWpJobs;
use App\Filament\Concerns\TailscaleOnly;
use App\Support\WpEngine;
use BackedEnum;
use Filament\Actions\Action;
use Filament\Forms\Components\CheckboxList;
use Filament\Forms\Components\TextInput;
use Filament\Pages\Page;
use Filament\Tables\Columns\TextColumn;
use Filament\Tables\Concerns\InteractsWithTable;
use Filament\Tables\Contracts\HasTable;
use Filament\Tables\Table;
use Livewire\Attributes\Url;
use UnitEnum;

/** WordPress kurulabilecek siteler ve sablonun (agfo.site) var olan siteye uygulanmasi. */
class WpInstall extends Page implements HasTable
{
    use InteractsWithTable;
    use StartsWpJobs;
    use TailscaleOnly;

    protected static string | BackedEnum | null $navigationIcon = 'heroicon-o-plus-circle';

    protected static string | UnitEnum | null $navigationGroup = 'WordPress';

    protected static ?string $navigationLabel = 'WordPress kur';

    protected static ?string $title = 'WordPress kur';

    protected static ?string $slug = 'wordpress/kur';

    protected static ?int $navigationSort = 4;

    protected string $view = 'filament.pages.wp-install';

    public ?string $error = null;

    #[Url(as: 'liste')]
    public string $tab = 'new';

    public const TABS = ['new' => 'Yeni kurulum', 'template' => 'Şablon uygula'];

    private const PARTS = ['theme' => 'Tema ve tema ayarları', 'pages' => 'Sayfalar', 'plugins' => 'Etkin eklentiler', 'mesh' => 'Mesh ve çökme koruması'];

    public function mount(): void
    {
        $this->tab = isset(self::TABS[$this->tab]) ? $this->tab : 'new';
    }

    public function openTab(string $tab): void
    {
        $this->tab = isset(self::TABS[$tab]) ? $tab : 'new';
        $this->flushCachedTableRecords();
    }

    public function getSubheading(): ?string
    {
        try {
            return $this->tab === 'template' ? 'Şablon: '.(WpEngine::template()['source'] ?? '') : null;
        } catch (\Throwable) {
            return null;
        }
    }

    /** @return array<string, array<string, mixed>> */
    public function rows(?string $search): array
    {
        try {
            $data = $this->tab === 'template' ? WpEngine::template() : WpEngine::freeSites();
            $this->error = implode(' · ', array_map(fn ($k, $v) => $k.': '.$v, array_keys($data['errors'] ?? []), $data['errors'] ?? [])) ?: null;
        } catch (\Throwable $e) {
            $this->error = $e->getMessage();

            return [];
        }
        $rows = [];
        foreach ($data[$this->tab === 'template' ? 'targets' : 'rows'] ?? [] as $r) {
            if (! $search || str_contains($r['domain'], mb_strtolower($search))) {
                $rows[$r['server'].'|'.$r['domain']] = $r + ['items' => null];
            }
        }

        return $rows;
    }

    public function table(Table $table): Table
    {
        return $table
            ->records(fn (?string $search): array => $this->rows($search))
            ->paginated(false)
            ->searchable()
            ->emptyStateHeading('Site yok')
            ->columns([
                TextColumn::make('domain')->label('Site')->weight('semibold'),
                TextColumn::make('server_label')->label('Sunucu'),
                TextColumn::make('items')->label('İçerik')->placeholder('—')->visible(fn (): bool => $this->tab === 'new')
                    ->formatStateUsing(fn (int $state): string => $state === 0 ? 'Boş' : ($state < 0 ? '—' : $state.' öğe · arşive taşınır')),
            ])
            ->recordActions([
                Action::make('install')->label('WordPress kur')->button()->icon('heroicon-o-plus')
                    ->visible(fn (): bool => $this->tab === 'new')
                    ->url(fn (array $record): string => (is_file(base_path('routes/dc.php')) ? '' : rtrim((string) config('agfo.dc_url'), '/')).'/agfo/wordpress?'
                        .http_build_query(['d' => $record['domain'], 'host' => $record['server']])),
                Action::make('template')->label('Şablonu uygula')->button()->icon('heroicon-o-document-duplicate')->color('gray')
                    ->visible(fn (): bool => $this->tab === 'template')
                    ->modalHeading(fn (array $record): string => $record['domain'].' · Şablon')
                    ->modalDescription('Aynı adlı tema ve eklentiler önce yedeklenir. Var olan sayfalar silinmez.')
                    ->modalSubmitActionLabel('Uygula')->modalCancelActionLabel('Vazgeç')
                    ->schema(fn (array $record): array => [
                        CheckboxList::make('parts')->hiddenLabel()->options(self::PARTS)->default(array_keys(self::PARTS))->required(),
                        TextInput::make('confirm')->label('Onay için site adını yazın')->placeholder($record['domain'])->required()->autocomplete(false)
                            ->in([$record['domain']])->validationMessages(['in' => 'Site adını aynen yazın.']),
                    ])
                    ->action(fn (array $record, array $data) => $this->startJob('/api/template/apply', [
                        'site' => $record['domain'], 'server' => $record['server'], 'parts' => array_values($data['parts']), 'confirm' => $record['domain'],
                    ])),
            ]);
    }

    protected function getHeaderActions(): array
    {
        return [
            Action::make('refresh')->label('Yenile')->icon('heroicon-o-arrow-path')->color('gray')->action(function (): void {
                WpEngine::forget('free', 'template');
                $this->flushCachedTableRecords();
            }),
        ];
    }
}
