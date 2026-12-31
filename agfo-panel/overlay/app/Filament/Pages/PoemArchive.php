<?php

namespace App\Filament\Pages;

use App\Filament\Concerns\SiirIsi;
use App\Support\Siir\SiirMotor;
use BackedEnum;
use Filament\Notifications\Notification;
use Filament\Pages\Page;
use Livewire\Attributes\Url;
use UnitEnum;

class PoemArchive extends Page
{
    use SiirIsi;

    private const OP = 'chat';

    protected static string | BackedEnum | null $navigationIcon = 'heroicon-o-archive-box';

    protected static string | UnitEnum | null $navigationGroup = 'Şiir';

    protected static ?string $navigationLabel = 'Arşiv';

    protected static ?string $title = 'Şiir Arşivi';

    protected static ?string $slug = 'siir-arsiv';

    protected static ?int $navigationSort = 13;

    protected string $view = 'filament.pages.poem-archive';

    public bool $ready = false;

    public string $search = '';

    /** @var array<int, array<string, mixed>> */
    public array $items = [];

    #[Url(as: 'poem')]
    public ?int $poemId = null;

    /** @var array<string, mixed>|null */
    public ?array $current = null;

    public string $body = '';

    public int $versionNo = 0;

    public string $message = '';

    public string $reply = '';

    public ?string $error = null;

    public function mount(): void
    {
        $this->ready = SiirMotor::ready();
        if ($this->ready) {
            $this->load();
            if ($this->poemId) {
                $this->open($this->poemId);
                if ($this->jobId) {
                    $this->tick();
                }
            }
        }
    }

    public function load(): void
    {
        $this->error = null;
        try {
            $res = SiirMotor::run('archive_list', ['search' => $this->search]);
            $this->items = array_values((array) ($res['items'] ?? []));
        } catch (\Throwable $e) {
            $this->error = $e->getMessage();
        }
    }

    public function open(int $id, int $version = 0): void
    {
        try {
            $res = SiirMotor::run('archive_get', array_filter(['poem_id' => $id, 'version_no' => $version]));
            $this->current = (array) ($res['poem'] ?? []);
            $this->body = (string) ($res['body'] ?? '');
            $this->versionNo = (int) ($res['version_no'] ?? ($this->current['current_version'] ?? 0));
            $this->poemId = $id;
            $this->reply = '';
            $this->busy = false;
        } catch (\Throwable $e) {
            Notification::make()->danger()->title('Şiir açılamadı')->body($e->getMessage())->send();
        }
    }

    public function ask(): void
    {
        $text = trim($this->message);
        if ($text === '' || ! $this->poemId) {
            return;
        }
        $this->reply = '';
        $this->begin(self::OP, ['poem_id' => $this->poemId, 'version_no' => $this->versionNo, 'message' => $text]);
    }

    /** @param  array<string, mixed>  $res */
    private function finish(array $res): void
    {
        $this->reply = (string) ($res['reply'] ?? '');
        $this->message = '';
    }

    /** Kullanici baska siiri secince suren is birakilir. */
    public function pick(int $id): void
    {
        $this->jobId = null;
        $this->open($id);
    }
}
