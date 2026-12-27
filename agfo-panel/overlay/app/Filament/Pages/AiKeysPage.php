<?php

namespace App\Filament\Pages;

use App\Filament\Concerns\TailscaleOnly;
use App\Support\AiClient;
use App\Support\AiKeys;
use App\Support\Settings;
use BackedEnum;
use Filament\Actions\Action;
use Filament\Forms\Components\Select;
use Filament\Forms\Components\TextInput;
use Filament\Notifications\Notification;
use Filament\Pages\Page;
use Filament\Schemas\Components\Utilities\Get;
use Filament\Tables\Columns\TextColumn;
use Filament\Tables\Concerns\InteractsWithTable;
use Filament\Tables\Contracts\HasTable;
use Filament\Tables\Table;
use Illuminate\Support\Facades\DB;
use Illuminate\Support\Carbon;
use Livewire\Attributes\Locked;
use Throwable;
use UnitEnum;

class AiKeysPage extends Page implements HasTable
{
    use InteractsWithTable;
    use TailscaleOnly;

    protected static string|BackedEnum|null $navigationIcon = 'heroicon-o-key';

    protected static string|UnitEnum|null $navigationGroup = 'AI';

    protected static ?string $navigationLabel = 'AI Anahtarları';

    protected static ?string $title = 'AI Anahtarları';

    protected static ?string $slug = 'ai-anahtarlari';

    protected static ?int $navigationSort = 1;

    protected string $view = 'filament.pages.ai-keys';

    #[Locked]
    public string $tab = 'anahtar';

    public function mount(): void
    {
        $this->tab = in_array($t = request()->query('tab'), ['site', 'uygulama'], true) ? $t : 'anahtar';
    }

    public function table(Table $table): Table
    {
        return match ($this->tab) {
            'site' => $this->siteTable($table),
            'uygulama' => $this->appTable($table),
            default => $this->keyTable($table),
        };
    }

    private function keyTable(Table $table): Table
    {
        return $table
            ->records(fn (): array => array_map(fn (array $k): array => ['secret' => AiKeys::mask($k['secret'])] + $k, AiKeys::keys()))
            ->paginated(false)
            ->emptyStateHeading('Anahtar yok')
            ->columns([
                TextColumn::make('label')->label('Sağlayıcı')->weight('semibold'),
                TextColumn::make('secret')->label('Anahtar'),
                TextColumn::make('addr')->label('Adres / bölge')->placeholder('—'),
                TextColumn::make('updated_at')->label('Değişti')->dateTime('d.m.Y H:i', 'Europe/Istanbul'),
            ])
            ->recordActions([
                Action::make('test')->label('Sına')->icon('heroicon-o-check-circle')->color('gray')
                    ->visible(fn (array $record): bool => AiKeys::testable($record['code']))
                    ->action(fn (array $record) => $this->attempt(function () use ($record): void {
                        AiKeys::test($record['code'])
                            ? Notification::make()->success()->title($record['label'].' anahtarı çalışıyor')->send()
                            : Notification::make()->danger()->title($record['label'].' anahtarı kabul etmedi')->send();
                    })),
                Action::make('edit')->label('Değiştir')->icon('heroicon-o-pencil-square')->visible(fn (): bool => AiKeys::hub() === '')
                    ->modalHeading(fn (array $record): string => $record['label'])->modalWidth('lg')->modalSubmitActionLabel('Kaydet')
                    ->fillForm(fn (array $record): array => ['code' => $record['code'], 'addr' => $record['addr'], 'addr_in' => $record['addr_in']])
                    ->schema(fn (array $record): array => $this->fields($record['code']))
                    ->action(fn (array $record, array $data) => $this->attempt(fn () => $this->store($record['code'], $data))),
                Action::make('delete')->label('Sil')->icon('heroicon-o-trash')->color('danger')->requiresConfirmation()->visible(fn (): bool => AiKeys::hub() === '')
                    ->modalHeading(fn (array $record): string => $record['label'].' anahtarı silinsin mi?')
                    ->modalDescription('Bütün sitelerden kalkar.')->modalSubmitActionLabel('Sil')
                    ->action(fn (array $record) => $this->attempt(function () use ($record): void {
                        AiKeys::forget($record['code']);
                        $this->spread('Silindi');
                    })),
            ]);
    }

    private function appTable(Table $table): Table
    {
        return $table
            ->records(fn (): array => DB::table('ai_apps')->orderBy('name')->get()->mapWithKeys(fn ($r): array => [$r->id => (array) $r])->all())
            ->paginated(false)
            ->emptyStateHeading('Uygulama yok')
            ->columns([
                TextColumn::make('name')->label('Uygulama')->weight('semibold'),
                TextColumn::make('state')->label('Durum')->badge()
                    ->state(fn (array $record): string => $record['status'] !== 'active' ? 'Kapalı' : ($record['last_error'] !== '' ? 'Son istek hatalı' : 'Açık'))
                    ->color(fn (string $state): string => ['Açık' => 'success', 'Son istek hatalı' => 'warning'][$state] ?? 'gray')
                    ->tooltip(fn (array $record): ?string => $record['last_error'] ?: null),
                TextColumn::make('last_model')->label('Son model')->placeholder('—'),
                TextColumn::make('calls')->label('İstek')->numeric(),
                TextColumn::make('seen_at')->label('Son kullanım')->dateTime('d.m.Y H:i', 'Europe/Istanbul')->placeholder('—'),
            ])
            ->recordActions([
                Action::make('toggle')->label(fn (array $record): string => $record['status'] === 'active' ? 'Kapat' : 'Aç')->icon('heroicon-o-power')
                    ->color(fn (array $record): string => $record['status'] === 'active' ? 'warning' : 'success')
                    ->requiresConfirmation(fn (array $record): bool => $record['status'] === 'active')
                    ->modalHeading(fn (array $record): string => $record['name'].' kapatılsın mı?')->modalDescription('Bu uygulamada AI çalışmaz.')
                    ->action(fn (array $record) => $this->attempt(function () use ($record): void {
                        DB::table('ai_apps')->where('id', $record['id'])->update(['status' => $record['status'] === 'active' ? 'off' : 'active']);
                    })),
            ]);
    }

    private function siteTable(Table $table): Table
    {
        return $table
            ->records(fn (): array => AiKeys::sites())
            ->paginated(false)
            ->emptyStateHeading('Site yok')
            ->columns([
                TextColumn::make('host')->label('Site')->weight('semibold'),
                TextColumn::make('state')->label('Durum')->badge()
                    ->state(fn (array $record): string => match (true) {
                        $record['status'] === 'off' => 'Kapalı',
                        ! $record['seen_at'] => 'Bağlanmadı',
                        $record['error'] !== '' => 'Ulaşılamadı',
                        default => $record['current'] ? 'Güncel' : 'Bekliyor',
                    })
                    ->color(fn (string $state): string => ['Güncel' => 'success', 'Bekliyor' => 'warning', 'Ulaşılamadı' => 'danger'][$state] ?? 'gray')
                    ->tooltip(fn (array $record): ?string => $record['error'] ?: null),
                TextColumn::make('seen_at')->label('Son alış')->dateTime('d.m.Y H:i', 'Europe/Istanbul')->placeholder('—'),
                TextColumn::make('version')->label('AI Manager')->placeholder('—'),
            ])
            ->recordActions([
                Action::make('again')->label('Yenile')->icon('heroicon-o-arrow-path')->color('gray')
                    ->visible(fn (array $record): bool => (bool) $record['seen_at'])
                    ->action(fn (array $record) => $this->attempt(fn () => $this->report(AiKeys::notify([$record['host']])))),
                Action::make('toggle')->label(fn (array $record): string => $record['status'] === 'off' ? 'Aç' : 'Kapat')
                    ->icon('heroicon-o-power')->color(fn (array $record): string => $record['status'] === 'off' ? 'success' : 'warning')
                    ->requiresConfirmation(fn (array $record): bool => $record['status'] !== 'off')
                    ->modalHeading(fn (array $record): string => $record['host'].' kapatılsın mı?')->modalDescription('Bu sitede AI çalışmaz.')
                    ->action(fn (array $record) => $this->attempt(function () use ($record): void {
                        AiKeys::status($record['host'], $record['status'] === 'off' ? 'active' : 'off');
                        $this->report(AiKeys::notify([$record['host']]));
                    })),
                Action::make('token')->label('Yeni site anahtarı')->icon('heroicon-o-key')->color('gray')
                    ->action(fn (array $record) => $this->attempt(fn () => $this->give($record['host']))),
            ]);
    }

    public function getSubheading(): ?string
    {
        if (AiKeys::hub() === '') {
            return null;
        }
        $error = (string) Settings::get('ai_keys.hub_error', '');

        return 'Merkez: '.AiKeys::host(AiKeys::hub()).' · Son alış: '.Carbon::parse(Settings::get('ai_keys.hub_seen'))->timezone('Europe/Istanbul')->format('d.m.Y H:i').($error !== '' ? ' · '.$error : '');
    }

    protected function getHeaderActions(): array
    {
        return [
            Action::make('model')->label('Varsayılan model')->icon('heroicon-o-cpu-chip')->color('gray')->visible(fn (): bool => $this->tab === 'anahtar' && AiKeys::keys())
                ->modalWidth('lg')->modalSubmitActionLabel('Kaydet')->fillForm(fn (): array => ['model' => AiClient::defaultModel()])
                ->schema(fn (): array => [AiEditor::modelField('model')->required()])
                ->action(fn (array $data) => $this->attempt(function () use ($data): void {
                    Settings::put('ai.default_model', $data['model']);
                    Notification::make()->success()->title('Kaydedildi')->send();
                })),
            Action::make('pull')->label('Merkezden yenile')->icon('heroicon-o-arrow-path')->visible(fn (): bool => $this->tab === 'anahtar' && AiKeys::hub() !== '')
                ->action(fn () => $this->attempt(function (): void {
                    $r = AiKeys::pull();
                    Notification::make()->status($r === 'closed' ? 'danger' : 'success')->title(['ok' => 'Anahtarlar yenilendi', 'same' => 'Anahtarlar güncel', 'closed' => 'Merkez bu paneli kapattı'][$r])->send();
                })),
            Action::make('unlink')->label('Merkezden ayır')->icon('heroicon-o-link-slash')->color('gray')->visible(fn (): bool => $this->tab === 'anahtar' && AiKeys::hub() !== '')
                ->requiresConfirmation()->modalHeading('Merkezden ayrılsın mı?')->modalDescription('Anahtarlar burada kalır, artık bu panelden değiştirilir.')
                ->action(fn () => $this->attempt(fn () => AiKeys::unlink())),
            Action::make('connect')->label('Merkeze bağlan')->icon('heroicon-o-link')->color('gray')->visible(fn (): bool => $this->tab === 'anahtar' && AiKeys::hub() === '' && ! AiKeys::keys())
                ->modalWidth('md')->modalSubmitActionLabel('Bağlan')
                ->schema([TextInput::make('hub')->label('Merkez')->placeholder('panel.agfo.tr')->required(), TextInput::make('token')->label('Site anahtarı')->password()->autocomplete('off')->required()])
                ->action(fn (array $data) => $this->attempt(function () use ($data): void {
                    Notification::make()->success()->title(AiKeys::connect($data['hub'], $data['token']).' merkezine bağlandı')->send();
                })),
            Action::make('add')->label('Anahtar ekle')->icon('heroicon-o-plus')->visible(fn (): bool => $this->tab === 'anahtar' && AiKeys::hub() === '')
                ->modalWidth('lg')->modalSubmitActionLabel('Kaydet')
                ->schema(fn (): array => [
                    Select::make('code')->label('Sağlayıcı')->options(array_diff_key(AiKeys::PROVIDERS, AiKeys::keys()))->required()->native(false)->live(),
                    ...$this->fields(null),
                ])
                ->action(fn (array $data) => $this->attempt(fn () => $this->store($data['code'], $data))),
            Action::make('site')->label('Site ekle')->icon('heroicon-o-plus')->visible(fn (): bool => $this->tab === 'site')
                ->modalWidth('md')->modalSubmitActionLabel('Site anahtarı üret')
                ->schema([TextInput::make('host')->label('Site')->placeholder('ornek.com')->required()])
                ->action(fn (array $data) => $this->attempt(fn () => $this->give($data['host']))),
            Action::make('all')->label('Hepsini yenile')->icon('heroicon-o-arrow-path')->color('gray')->visible(fn (): bool => $this->tab === 'site')
                ->action(fn () => $this->attempt(fn () => $this->report(AiKeys::notify()))),
        ];
    }

    /** @return array<int, TextInput> */
    private function fields(?string $code): array
    {
        $is = fn (Get $get, array $codes): bool => in_array($code ?? $get('code'), $codes, true);

        return [
            TextInput::make('key')->label('Anahtar')->password()->revealable()->autocomplete('off')->maxLength(4000)
                ->placeholder($code ? 'Kayıtlı' : null)->required($code === null),
            TextInput::make('addr')->label(fn (Get $get): string => $is($get, ['bedrock']) ? 'Bölge' : 'Dış adres')
                ->visible(fn (Get $get): bool => $is($get, AiKeys::ADDRESSED))
                ->rule(fn (Get $get): string => $is($get, ['bedrock']) ? 'regex:/^[a-z0-9-]+$/' : 'starts_with:https://')->maxLength(300),
            TextInput::make('addr_in')->label('Hetzner içi adres')->visible(fn (Get $get): bool => $is($get, ['freellmapi', 'ema']))
                ->rule('regex:#^https?://#')->maxLength(300),
        ];
    }

    private function store(string $code, array $data): void
    {
        if (AiKeys::hub() !== '') {
            throw new \RuntimeException('Anahtarlar merkezden yönetiliyor.');
        }
        AiKeys::put($code, $data['key'] ?? '', (string) ($data['addr'] ?? ''), (string) ($data['addr_in'] ?? ''));
        $this->spread('Kaydedildi');
    }

    /** Degisiklik sitelere yanit gonderildikten sonra dagitilir; ekran beklemez. */
    private function spread(string $title): void
    {
        dispatch(fn () => AiKeys::notify())->afterResponse();
        Notification::make()->success()->title($title)->body('Sitelere dağıtılıyor.')->send();
    }

    private function give(string $host): void
    {
        $token = AiKeys::issue($host);
        Notification::make()->success()->persistent()->title(AiKeys::host($host).' site anahtarı')
            ->body('<code style="word-break:break-all;user-select:all">'.$token.'</code><br>Merkez: <code style="user-select:all">'.e((string) config('app.url')).'</code>')->send();
    }

    /** @param  array<string, string>  $r */
    private function report(array $r): void
    {
        $bad = array_filter($r, fn (string $v): bool => ! in_array($v, ['ok', 'same', 'closed'], true));
        $bad
            ? Notification::make()->danger()->title(count($bad).' site yenilenemedi')->body(e(implode(' · ', array_map(fn ($h, $v) => $h.': '.$v, array_keys($bad), $bad))))->send()
            : Notification::make()->success()->title(count($r).' site güncel')->send();
    }

    private function attempt(callable $do): void
    {
        try {
            $do();
        } catch (Throwable $e) {
            report_if(! $e instanceof \RuntimeException, $e);
            Notification::make()->danger()->title('Olmadı')->body(e($e instanceof \RuntimeException ? $e->getMessage() : 'Beklenmeyen hata'))->send();
        }
        $this->flushCachedTableRecords();
    }
}
