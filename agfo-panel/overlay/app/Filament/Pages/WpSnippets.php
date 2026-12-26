<?php

namespace App\Filament\Pages;

use App\Filament\Concerns\StartsWpJobs;
use App\Filament\Concerns\TailscaleOnly;
use App\Support\WpEngine;
use BackedEnum;
use Filament\Actions\Action;
use Filament\Notifications\Notification;
use Filament\Pages\Page;
use Filament\Tables\Columns\TextColumn;
use Filament\Tables\Concerns\InteractsWithTable;
use Filament\Tables\Contracts\HasTable;
use Filament\Tables\Enums\FiltersLayout;
use Filament\Tables\Filters\SelectFilter;
use Filament\Tables\Table;
use UnitEnum;

/** Sitelerdeki AGFO Snippet Editor kodlari: listele, ac/kapat, duzenlemeye gec. */
class WpSnippets extends Page implements HasTable
{
    use InteractsWithTable;
    use StartsWpJobs;
    use TailscaleOnly;

    public const PLUGIN = 'agfo-snippet-editor';

    public const PLACES = ['functions' => 'Her yerde', 'header' => 'Üst kısım', 'footer' => 'Alt kısım'];

    protected static string | BackedEnum | null $navigationIcon = 'heroicon-o-code-bracket';

    protected static string | UnitEnum | null $navigationGroup = 'WordPress';

    protected static ?string $navigationLabel = 'Snippet Editor';

    protected static ?string $title = 'Snippet Editor';

    protected static ?string $slug = 'wordpress/snippetler';

    protected static ?int $navigationSort = 7;

    protected string $view = 'filament.pages.wp-table';

    public ?string $error = null;

    public ?string $at = null;

    /** @return array<string, string> */
    public static function sites(): array
    {
        try {
            $plugin = collect(WpEngine::overview()['plugins'] ?? [])->firstWhere('slug', self::PLUGIN);
        } catch (\Throwable $e) {
            return [];
        }

        return collect($plugin['sites'] ?? [])
            ->mapWithKeys(fn (array $s): array => [$s['site'] => $s['site'].(empty($s['active']) ? ' · eklenti kapalı' : '')])->all();
    }

    private function site(): ?string
    {
        $site = $this->tableFilters['site']['value'] ?? null;

        return is_string($site) && isset(self::sites()[$site]) ? $site : null;
    }

    /** @return array<string, array<string, mixed>> */
    public function rows(?string $search): array
    {
        $this->error = null;
        if (! $site = $this->site()) {
            return [];
        }
        try {
            $data = WpEngine::snippets($site);
        } catch (\Throwable $e) {
            $this->error = $e->getMessage();

            return [];
        }
        if (! empty($data['safe_mode'])) {
            $this->error = 'Güvenli mod açık: bu sitede snippet çalışmıyor.';
        }
        $only = $this->tableFilters['state']['value'] ?? null;
        $rows = [];
        foreach ($data['rows'] ?? [] as $r) {
            if (($only === 'on' && ! $r['active']) || ($only === 'off' && $r['active'])
                || ($search && ! str_contains(mb_strtolower($r['title'].' '.$r['id']), mb_strtolower($search)))) {
                continue;
            }
            $r['state'] = $r['error'] !== '' ? 'error' : ($r['active'] ? ($data['engine'] ? 'on' : 'idle') : 'off');
            $r['site'] = $site;
            $rows[$site.'|'.$r['id']] = $r;
        }

        return $rows;
    }

    public function table(Table $table): Table
    {
        $editable = fn (array $record): bool => ! $record['locked'] && $record['type'] === 'php';

        return $table
            ->records(fn (?string $search): array => $this->rows($search))
            ->deferLoading()
            ->paginated(false)
            ->searchable()
            ->deferFilters(false)
            ->persistFiltersInSession()
            ->filtersLayout(FiltersLayout::AboveContent)
            ->filters([
                SelectFilter::make('site')->label('Site')->options(fn (): array => self::sites())->searchable()->placeholder('Site seçin'),
                SelectFilter::make('state')->label('Durum')->options(['on' => 'Açık', 'off' => 'Kapalı']),
            ])
            ->emptyStateHeading(fn (): string => $this->site() ? 'Snippet yok' : 'Site seçin')
            ->columns([
                TextColumn::make('title')->label('Snippet')->weight('semibold')->wrap()
                    ->description(fn (array $record): string => '#'.$record['id'].($record['locked'] ? ' · kilitli' : '')),
                TextColumn::make('location')->label('Yer')->formatStateUsing(fn (string $state): string => self::PLACES[$state] ?? $state),
                TextColumn::make('modified')->label('Değişiklik')->dateTime('d.m.Y H:i', 'Europe/Istanbul'),
                TextColumn::make('state')->label('Durum')->badge()
                    ->formatStateUsing(fn (string $state): string => ['on' => 'Çalışıyor', 'idle' => 'Eklenti kapalı', 'error' => 'Hata'][$state] ?? 'Kapalı')
                    ->color(fn (string $state): string => ['on' => 'success', 'idle' => 'warning', 'error' => 'danger'][$state] ?? 'gray')
                    ->tooltip(fn (array $record): ?string => $record['error'] ?: null),
            ])
            ->recordActions([
                Action::make('edit')->label('Düzenle')->icon('heroicon-o-pencil-square')->visible($editable)
                    ->url(fn (array $record): string => WpSnippetEdit::getUrl(['site' => $record['site'], 'id' => $record['id']])),
                Action::make('toggle')->visible($editable)
                    ->label(fn (array $record): string => $record['active'] ? 'Durdur' : 'Çalıştır')
                    ->icon(fn (array $record): string => $record['active'] ? 'heroicon-o-stop' : 'heroicon-o-play')
                    ->color(fn (array $record): string => $record['active'] ? 'gray' : 'success')
                    ->requiresConfirmation()
                    ->modalHeading(fn (array $record): string => $record['title'])
                    ->modalDescription(fn (array $record): string => $record['site'])
                    ->modalSubmitActionLabel(fn (array $record): string => $record['active'] ? 'Durdur' : 'Çalıştır')->modalCancelActionLabel('Vazgeç')
                    ->action(function (array $record): void {
                        try {
                            $res = WpEngine::snippetDo('toggle', $record['site'], (int) $record['id'], ['active' => ! $record['active']]);
                            if (empty($res['ok'])) {
                                throw new \RuntimeException((string) $res['error']);
                            }
                            Notification::make()->success()->title($record['active'] ? 'Durduruldu' : 'Çalışıyor')->send();
                        } catch (\Throwable $e) {
                            $this->fail($e);
                        }
                        $this->flushCachedTableRecords();
                    }),
            ]);
    }

    protected function getHeaderActions(): array
    {
        return [
            Action::make('new')->label('Yeni')->icon('heroicon-o-plus')
                ->url(fn (): string => WpSnippetEdit::getUrl(array_filter(['site' => $this->site()]))),
        ];
    }
}
