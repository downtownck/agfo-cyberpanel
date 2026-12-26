<?php

namespace App\Filament\Pages;

use App\Filament\Concerns\StartsWpJobs;
use App\Filament\Concerns\TailscaleOnly;
use App\Support\WpEngine;
use Filament\Actions\Action;
use Filament\Forms\Components\CodeEditor;
use Filament\Forms\Components\CodeEditor\Enums\Language;
use Filament\Forms\Components\Select;
use Filament\Forms\Components\TextInput;
use Filament\Forms\Components\Toggle;
use Filament\Notifications\Notification;
use Filament\Pages\Page;
use Filament\Schemas\Components\Grid;
use Filament\Schemas\Schema;
use Illuminate\Contracts\Support\Htmlable;
use Illuminate\Support\Carbon;
use Livewire\Attributes\Locked;

/** Tek snippet: kodu panelde duzenle, siteye gonder. */
class WpSnippetEdit extends Page
{
    use StartsWpJobs;
    use TailscaleOnly;

    protected static bool $shouldRegisterNavigation = false;

    protected static ?string $slug = 'wordpress/snippet';

    protected string $view = 'filament.pages.wp-snippet-edit';

    public ?array $data = [];

    #[Locked]
    public int $id = 0;

    #[Locked]
    public string $site = '';

    #[Locked]
    public string $base = '';

    #[Locked]
    public ?string $error = null;

    /** Kod alani wire:ignore ile cizilir; disaridan yeni kod gelince anahtari degistirip yeniden cizdiririz. */
    #[Locked]
    public int $rev = 0;

    public function mount(): void
    {
        $sites = WpSnippets::sites();
        $site = (string) request()->query('site', '');
        $this->site = isset($sites[$site]) ? $site : '';
        $this->id = max(0, (int) request()->query('id', 0));
        $row = ['title' => '', 'code' => "<?php\n", 'location' => 'functions', 'priority' => 10, 'active' => false];
        if ($this->id) {
            try {
                if (! $this->site) {
                    throw new \RuntimeException('Site bulunamadı');
                }
                $row = WpEngine::snippet($this->site, $this->id);
                $this->base = (string) $row['base'];
                if ($row['locked'] || $row['type'] !== 'php') {
                    throw new \RuntimeException($row['locked'] ? 'Snippet kilitli' : 'Yalnız PHP snippet düzenlenir');
                }
            } catch (\Throwable $e) {
                $this->error = $e->getMessage();
            }
        }
        if (! $this->id && ($lib = (string) request()->query('lib', ''))) {
            try {
                $row = array_merge($row, array_intersect_key(WpEngine::libraryGet($lib), array_flip(['title', 'code', 'location'])));
            } catch (\Throwable $e) {
                $this->error = $e->getMessage();
            }
        }
        $this->form->fill(['site' => $this->site ?: null] + array_intersect_key($row, array_flip(['title', 'code', 'location', 'priority', 'active'])));
    }

    public function getTitle(): string | Htmlable
    {
        return $this->id ? $this->site.' · #'.$this->id : 'Yeni snippet';
    }

    public function form(Schema $schema): Schema
    {
        return $schema
            ->components([
                Grid::make(['default' => 1, 'md' => 4])->schema([
                    Select::make('site')->label('Site')->options(fn (): array => WpSnippets::sites())->required()
                        ->disabled(fn (): bool => $this->id > 0)->dehydrated(),
                    TextInput::make('title')->label('Ad')->required()->maxLength(200),
                    Select::make('location')->label('Yer')->options(WpSnippets::PLACES)->required()->selectablePlaceholder(false),
                    TextInput::make('priority')->label('Sıra')->numeric()->minValue(1)->maxValue(999)->required(),
                ]),
                CodeEditor::make('code')->key(fn (): string => 'code-'.$this->rev)->label('Kod')->language(Language::Php)->required(),
                Toggle::make('active')->label('Çalışsın'),
            ])
            ->statePath('data');
    }

    public function save(): void
    {
        $data = $this->form->getState();
        $site = $this->id ? $this->site : (string) $data['site'];
        if (! isset(WpSnippets::sites()[$site])) {
            $this->fail(new \RuntimeException('Site seçin'));

            return;
        }
        try {
            $res = WpEngine::snippetDo('save', $site, $this->id, [
                'title' => $data['title'], 'code' => $data['code'], 'location' => $data['location'],
                'priority' => (int) $data['priority'], 'active' => (bool) $data['active'], 'base' => $this->base,
            ]);
        } catch (\Throwable $e) {
            $this->fail($e, 'Gönderilmedi');

            return;
        }
        $this->site = $site;
        $this->id = (int) $res['id'];
        $this->base = (string) $res['base'];
        if (empty($res['ok'])) {
            $this->fail(new \RuntimeException((string) $res['error']), 'Geri alındı');

            return;
        }
        Notification::make()->success()->title($site.' · gönderildi')
            ->body(empty($res['engine']) && $data['active'] ? 'Snippet Editor bu sitede kapalı, kod çalışmaz.' : null)->send();
    }

    /** @return array<int, array<string, mixed>> */
    private function history(): array
    {
        try {
            return $this->id ? WpEngine::snippet($this->site, $this->id)['history'] ?? [] : [];
        } catch (\Throwable $e) {
            return [];
        }
    }

    protected function getHeaderActions(): array
    {
        return [
            Action::make('back')->label('Liste')->icon('heroicon-o-arrow-left')->color('gray')->url(WpSnippets::getUrl()),
            Action::make('library')->label('Kütüphaneye ekle')->icon('heroicon-o-bookmark')->color('gray')
                ->visible(fn (): bool => ! $this->error)
                ->modalSubmitActionLabel('Ekle')->modalCancelActionLabel('Vazgeç')
                ->fillForm(fn (): array => ['title' => $this->data['title'] ?? '', 'cat' => 'Diğer'])
                ->schema([
                    TextInput::make('title')->label('Ad')->required()->maxLength(200),
                    Select::make('cat')->label('Kategori')->options(WpLibrary::CATEGORIES)->required(),
                    TextInput::make('desc')->label('Ne yapar')->maxLength(300),
                ])
                ->action(function (array $data): void {
                    try {
                        WpEngine::libraryPut($data + ['code' => (string) ($this->data['code'] ?? ''), 'location' => $this->data['location'] ?? 'functions', 'shelf' => 'library']);
                        Notification::make()->success()->title('Kütüphaneye eklendi')->send();
                    } catch (\Throwable $e) {
                        $this->fail($e);
                    }
                }),
            Action::make('history')->label('Önceki sürümler')->icon('heroicon-o-clock')->color('gray')
                ->visible(fn (): bool => $this->id > 0 && ! $this->error)
                ->modalSubmitActionLabel('Düzenleyiciye al')->modalCancelActionLabel('Vazgeç')
                ->schema(fn (): array => [
                    Select::make('index')->label('Sürüm')->required()->options(collect($this->history())
                        ->map(fn (array $h): string => Carbon::createFromTimestamp($h['time'], 'Europe/Istanbul')->format('d.m.Y H:i').' · '.$h['title'])->all()),
                ])
                ->action(function (array $data): void {
                    if ($h = $this->history()[(int) $data['index']] ?? null) {
                        $this->data['code'] = $h['code'];
                        $this->data['title'] = $h['title'];
                        $this->rev++;
                    }
                }),
            Action::make('trash')->label('Sil')->icon('heroicon-o-trash')->color('danger')
                ->visible(fn (): bool => $this->id > 0 && ! $this->error)
                ->requiresConfirmation()->modalHeading(fn (): string => (string) ($this->data['title'] ?? ''))
                ->modalDescription('Çöp kutusuna gider.')->modalSubmitActionLabel('Sil')->modalCancelActionLabel('Vazgeç')
                ->action(function (): void {
                    try {
                        WpEngine::snippetDo('trash', $this->site, $this->id);
                    } catch (\Throwable $e) {
                        $this->fail($e);

                        return;
                    }
                    Notification::make()->success()->title('Silindi')->send();
                    $this->redirect(WpSnippets::getUrl());
                }),
        ];
    }
}
