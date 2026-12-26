<?php

namespace App\Filament\Pages;

use App\Filament\Concerns\StartsWpJobs;
use App\Filament\Concerns\TailscaleOnly;
use App\Support\WpEngine;
use BackedEnum;
use Filament\Actions\Action;
use Filament\Actions\ActionGroup;
use Filament\Forms\Components\Select;
use Filament\Forms\Components\TextInput;
use Filament\Notifications\Notification;
use Filament\Pages\Page;
use Filament\Tables\Columns\TextColumn;
use Filament\Tables\Concerns\InteractsWithTable;
use Filament\Tables\Contracts\HasTable;
use Filament\Tables\Enums\FiltersLayout;
use Filament\Tables\Filters\SelectFilter;
use Filament\Tables\Table;
use Illuminate\Pagination\LengthAwarePaginator;
use UnitEnum;

/** Snippet kutuphanesi: kodlar sunucuda durur, secilen siteye gonderilir. */
class WpLibrary extends Page implements HasTable
{
    use InteractsWithTable;
    use StartsWpJobs;
    use TailscaleOnly;

    public const CATEGORIES = ['Yönetim' => 'Yönetim', 'İçerik' => 'İçerik', 'Görünüm' => 'Görünüm', 'Güvenlik' => 'Güvenlik',
        'Bakım' => 'Bakım', 'Teşhis' => 'Teşhis', 'Siteye özel' => 'Siteye özel', 'Diğer' => 'Diğer'];

    protected static string | BackedEnum | null $navigationIcon = 'heroicon-o-bookmark-square';

    protected static string | UnitEnum | null $navigationGroup = 'WordPress';

    protected static ?string $navigationLabel = 'Snippet kütüphanesi';

    protected static ?string $title = 'Snippet kütüphanesi';

    protected static ?string $slug = 'wordpress/snippet-kutuphanesi';

    protected static ?int $navigationSort = 8;

    protected string $view = 'filament.pages.wp-table';

    public ?string $error = null;

    public ?string $at = null;

    /** @return array<string, array<string, mixed>> */
    private function rows(?string $search, ?array $filters): array
    {
        try {
            $this->error = null;
            $rows = WpEngine::library();
        } catch (\Throwable $e) {
            $this->error = $e->getMessage();

            return [];
        }
        $shelf = $filters['shelf']['value'] ?? null;
        $cat = $filters['cat']['value'] ?? null;
        $q = mb_strtolower((string) $search);

        return collect($rows)
            ->filter(fn (array $r): bool => (! $shelf || $r['shelf'] === $shelf) && (! $cat || $r['cat'] === $cat)
                && ($q === '' || str_contains(mb_strtolower($r['title'].' '.$r['desc'].' '.implode(' ', $r['sources'] ?? [])), $q)))
            ->keyBy('id')->all();
    }

    public function table(Table $table): Table
    {
        return $table
            ->records(function (?string $search, ?array $filters, int $page, int | string $recordsPerPage): LengthAwarePaginator {
                $rows = collect($this->rows($search, $filters));
                $per = is_numeric($recordsPerPage) ? (int) $recordsPerPage : max(1, $rows->count());

                return new LengthAwarePaginator($rows->forPage($page, $per), $rows->count(), $per, $page);
            })
            ->deferLoading()
            ->paginated([25, 50, 100])
            ->defaultPaginationPageOption(50)
            ->searchable()
            ->deferFilters(false)
            ->filtersLayout(FiltersLayout::AboveContent)
            ->filters([
                SelectFilter::make('shelf')->label('Raf')->options(['library' => 'Kütüphane', 'archive' => 'Arşiv'])->default('library'),
                SelectFilter::make('cat')->label('Kategori')->options(self::CATEGORIES),
            ])
            ->emptyStateHeading('Kayıt yok')
            ->columns([
                TextColumn::make('title')->label('Snippet')->weight('semibold')->wrap()
                    ->description(fn (array $record): ?string => $record['desc'] ?: null),
                TextColumn::make('cat')->label('Kategori')->badge()->color('gray'),
                TextColumn::make('sources')->label('Geldiği site')->wrap()->size('sm')
                    ->state(fn (array $record): string => implode(', ', $record['sources'] ?? []))->placeholder('—'),
            ])
            ->recordActions([
                Action::make('send')->label('Siteye gönder')->icon('heroicon-o-paper-airplane')
                    ->url(fn (array $record): string => WpSnippetEdit::getUrl(['lib' => $record['id']])),
                ActionGroup::make([
                    Action::make('edit')->label('Bilgiyi düzenle')->icon('heroicon-o-pencil-square')
                        ->modalSubmitActionLabel('Kaydet')->modalCancelActionLabel('Vazgeç')
                        ->fillForm(fn (array $record): array => $record)
                        ->schema([
                            TextInput::make('title')->label('Ad')->required()->maxLength(200),
                            Select::make('cat')->label('Kategori')->options(self::CATEGORIES)->required(),
                            TextInput::make('desc')->label('Ne yapar')->maxLength(300),
                        ])
                        ->action(fn (array $record, array $data) => $this->change(fn () => WpEngine::libraryPut(['id' => $record['id'], 'title' => $data['title'],
                            'cat' => $data['cat'], 'desc' => (string) $data['desc']]), 'Kaydedildi')),
                    Action::make('shelf')->icon('heroicon-o-archive-box')
                        ->label(fn (array $record): string => $record['shelf'] === 'archive' ? 'Kütüphaneye al' : 'Arşive al')
                        ->action(fn (array $record) => $this->change(fn () => WpEngine::libraryPut(['id' => $record['id'],
                            'shelf' => $record['shelf'] === 'archive' ? 'library' : 'archive']), 'Taşındı')),
                    Action::make('delete')->label('Sil')->icon('heroicon-o-trash')->color('danger')
                        ->requiresConfirmation()->modalHeading(fn (array $record): string => $record['title'])
                        ->modalDescription('Kalıcı olarak silinir.')->modalSubmitActionLabel('Sil')->modalCancelActionLabel('Vazgeç')
                        ->action(fn (array $record) => $this->change(fn () => WpEngine::libraryDelete($record['id']), 'Silindi')),
                ]),
            ]);
    }

    private function change(\Closure $do, string $done): void
    {
        try {
            $do();
            Notification::make()->success()->title($done)->send();
        } catch (\Throwable $e) {
            $this->fail($e);
        }
        $this->flushCachedTableRecords();
    }
}
