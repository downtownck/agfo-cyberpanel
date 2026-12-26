<?php

namespace App\Filament\Pages;

use App\Filament\Concerns\TailscaleOnly;
use App\Support\WpEngine;
use BackedEnum;
use Filament\Actions\Action;
use Filament\Actions\ActionGroup;
use Filament\Notifications\Notification;
use Filament\Pages\Page;
use Filament\Tables\Columns\TextColumn;
use Filament\Tables\Concerns\InteractsWithTable;
use Filament\Tables\Contracts\HasTable;
use Filament\Tables\Table;
use UnitEnum;

class WpSecurity extends Page implements HasTable
{
    use InteractsWithTable;
    use TailscaleOnly;

    protected static string | BackedEnum | null $navigationIcon = 'heroicon-o-shield-check';

    protected static string | UnitEnum | null $navigationGroup = 'WordPress';

    protected static ?string $navigationLabel = 'Güvenlik';

    protected static ?string $title = 'Güvenlik';

    protected static ?string $slug = 'wordpress/guvenlik';

    protected static ?int $navigationSort = 2;

    protected string $view = 'filament.pages.wp-table';

    public ?string $error = null;

    public ?string $at = null;

    private const LEVELS = [
        'ok' => ['Korunuyor', 'success'],
        'old' => ['Eski sürüm', 'warning'],
        'changed' => ['Dosya farklı', 'danger'],
        'off' => ['Kapalı', 'danger'],
        'none' => ['Korunmuyor', 'danger'],
    ];

    /** @return array<string, array<string, mixed>> */
    public function rows(?string $search = null): array
    {
        try {
            $data = WpEngine::guard();
            $this->error = implode(' · ', array_map(fn ($k, $v) => $k.': '.$v, array_keys($data['errors'] ?? []), $data['errors'] ?? [])) ?: null;
        } catch (\Throwable $e) {
            $this->error = $e->getMessage();

            return [];
        }
        $rows = [];
        foreach ($data['rows'] ?? [] as $r) {
            if (! $search || str_contains($r['domain'], mb_strtolower($search))) {
                $rows[$r['server'].'|'.$r['domain']] = $r;
            }
        }

        return $rows;
    }

    private function run(array $record, string $op, string $done): void
    {
        try {
            WpEngine::guardSet($record['server'], $record['domain'], $op);
            Notification::make()->success()->title($record['domain'].' · '.$done)->send();
        } catch (\Throwable $e) {
            Notification::make()->danger()->title($record['domain'])->body($e->getMessage())->persistent()->send();
        }
        WpEngine::forget('guard');
        $this->flushCachedTableRecords();
    }

    public function table(Table $table): Table
    {
        return $table
            ->records(fn (?string $search): array => $this->rows($search))
            ->deferLoading()
            ->paginated(false)
            ->searchable()
            ->emptyStateHeading('Site yok')
            ->columns([
                TextColumn::make('domain')->label('Site')->weight('semibold'),
                TextColumn::make('server_label')->label('Sunucu'),
                TextColumn::make('level')->label('Yönetici koruması')->badge()
                    ->formatStateUsing(fn (string $state): string => self::LEVELS[$state][0] ?? $state)
                    ->color(fn (string $state): string => self::LEVELS[$state][1] ?? 'gray'),
                TextColumn::make('version')->label('Sürüm')->placeholder('—'),
                TextColumn::make('loader')->label('Çökme koruması')->badge()
                    ->getStateUsing(fn (array $record): string => ($record['loader'] ?? '') ? 'Var' : 'Yok')
                    ->color(fn (string $state): string => $state === 'Var' ? 'success' : 'warning'),
            ])
            ->recordActions([
                Action::make('install')->icon('heroicon-o-shield-check')
                    ->label(fn (array $record): string => $record['level'] === 'none' ? 'Kur' : 'Güncelle')
                    ->visible(fn (array $record): bool => in_array($record['level'], ['none', 'old', 'changed'], true))
                    ->requiresConfirmation()->modalDescription(null)
                    ->action(fn (array $record) => $this->run($record, 'install', 'kuruldu')),
                Action::make('enable')->label('Aç')->icon('heroicon-o-lock-closed')
                    ->visible(fn (array $record): bool => $record['level'] === 'off')
                    ->action(fn (array $record) => $this->run($record, 'enable', 'açıldı')),
                Action::make('loader')->label('Çökme koruması kur')->icon('heroicon-o-lifebuoy')->color('warning')
                    ->visible(fn (array $record): bool => ! ($record['loader'] ?? ''))
                    ->requiresConfirmation()->modalDescription(null)
                    ->action(function (array $record): void {
                        try {
                            WpEngine::recoveryDo($record['server'], $record['domain'], 'install_loader');
                            Notification::make()->success()->title($record['domain'].' · çökme koruması kuruldu')->send();
                        } catch (\Throwable $e) {
                            Notification::make()->danger()->title($record['domain'])->body($e->getMessage())->persistent()->send();
                        }
                        WpEngine::forget('guard');
                        $this->flushCachedTableRecords();
                    }),
                ActionGroup::make([
                    Action::make('log')->label('Kayıt')->icon('heroicon-o-document-text')
                        ->visible(fn (array $record): bool => (bool) $record['installed'])
                        ->modalHeading(fn (array $record): string => $record['domain'].' · Kayıt')
                        ->modalContent(fn (array $record) => view('filament.pages.wp-log', ['lines' => $record['log'] ?? []]))
                        ->modalSubmitAction(false)->modalCancelActionLabel('Kapat'),
                    Action::make('disable')->label('Korumayı kapat')->icon('heroicon-o-lock-open')->color('danger')
                        ->visible(fn (array $record): bool => $record['installed'] && ! $record['off'])
                        ->requiresConfirmation()->modalDescription(null)
                        ->action(fn (array $record) => $this->run($record, 'disable', 'koruma kapatıldı')),
                    Action::make('remove')->label('Kaldır')->icon('heroicon-o-trash')->color('danger')
                        ->visible(fn (array $record): bool => (bool) $record['installed'])
                        ->requiresConfirmation()->modalDescription(null)
                        ->action(fn (array $record) => $this->run($record, 'remove', 'kaldırıldı')),
                ]),
            ]);
    }

    protected function getHeaderActions(): array
    {
        return [
            Action::make('refresh')->label('Yenile')->icon('heroicon-o-arrow-path')->color('gray')
                ->action(function (): void {
                    WpEngine::forget('guard');
                    $this->flushCachedTableRecords();
                }),
        ];
    }
}
