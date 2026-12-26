<?php

namespace App\Filament\Pages;

use App\Filament\Concerns\TailscaleOnly;
use App\Support\AiKeys;
use BackedEnum;
use Filament\Actions\Action;
use Filament\Pages\Page;
use Filament\Tables\Columns\TextColumn;
use Filament\Tables\Concerns\InteractsWithTable;
use Filament\Tables\Contracts\HasTable;
use Filament\Tables\Table;
use Illuminate\Support\Facades\DB;
use Livewire\Attributes\Locked;
use UnitEnum;

class AiTest extends Page implements HasTable
{
    use InteractsWithTable;
    use TailscaleOnly;

    protected static string|BackedEnum|null $navigationIcon = 'heroicon-o-beaker';

    protected static string|UnitEnum|null $navigationGroup = 'AI';

    protected static ?string $navigationLabel = 'AI Test Merkezi';

    protected static ?string $title = 'AI Test Merkezi';

    protected static ?string $slug = 'ai-test';

    protected static ?int $navigationSort = 0;

    protected string $view = 'filament.pages.ai-test';

    #[Locked]
    public string $tab = 'test';

    /** Acilan eski test. */
    #[Locked]
    public ?array $old = null;

    public static function getNavigationItemActiveRoutePattern(): string|array
    {
        return [static::getRouteName(), AiEditor::getRouteName(), AiConnection::getRouteName()];
    }

    public function mount(): void
    {
        $this->tab = request()->query('tab') === 'gecmis' ? 'gecmis' : 'test';
        if ($test = DB::table('ai_tests')->find((int) request()->query('no'))) {
            $this->tab = 'test';
            $this->old = ['prompt' => $test->prompt, 'system' => (string) $test->system,
                'results' => DB::table('ai_test_results')->where('test_id', $test->id)->orderBy('id')->get()->map(fn ($r): array => (array) $r + ['l' => AiKeys::PROVIDERS[$r->provider] ?? $r->provider])->all()];
        }
    }

    public function table(Table $table): Table
    {
        return $table
            ->records(function (): array {
                $res = DB::table('ai_test_results')->select('test_id', 'model')->orderBy('id')->get()->groupBy('test_id');

                return DB::table('ai_tests')->orderByDesc('id')->limit(100)->get()->mapWithKeys(fn ($t): array => [$t->id => [
                    'id' => $t->id, 'prompt' => mb_strimwidth((string) preg_replace('/\s+/u', ' ', $t->prompt), 0, 110, '…'), 'created_at' => $t->created_at,
                    'models' => ($res[$t->id] ?? collect())->pluck('model')->unique()->implode(', '),
                ]])->all();
            })
            ->paginated(false)
            ->emptyStateHeading('Test yok')
            ->recordUrl(fn (array $record): string => static::getUrl(['no' => $record['id']]))
            ->columns([
                TextColumn::make('created_at')->label('Tarih')->dateTime('d.m.Y H:i', 'Europe/Istanbul'),
                TextColumn::make('prompt')->label('Soru')->wrap(),
                TextColumn::make('models')->label('Modeller')->wrap(),
            ])
            ->recordActions([
                Action::make('delete')->label('Sil')->icon('heroicon-o-trash')->color('danger')->requiresConfirmation()->modalHeading('Test silinsin mi?')->modalSubmitActionLabel('Sil')
                    ->action(function (array $record): void {
                        DB::table('ai_tests')->where('id', $record['id'])->delete();
                        $this->flushCachedTableRecords();
                    }),
            ]);
    }
}
