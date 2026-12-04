<?php

namespace App\Filament\Pages;

use App\Support\Mailbox;
use BackedEnum;
use Filament\Notifications\Notification;
use Filament\Pages\Page;
use Livewire\Attributes\Url;
use UnitEnum;

class MailInbox extends Page
{
    protected static string | BackedEnum | null $navigationIcon = 'heroicon-o-inbox';

    protected static string | UnitEnum | null $navigationGroup = 'E-posta';

    protected static ?string $navigationLabel = 'Gelen Kutusu';

    protected static ?string $title = 'Gelen Kutusu';

    protected static ?string $slug = 'eposta-gelen';

    protected static ?int $navigationSort = 22;

    protected string $view = 'filament.pages.mail-inbox';

    #[Url(as: 'box')]
    public string $box = '';

    /** @var array<int, string> */
    public array $boxes = [];

    /** @var array<int, array<string, mixed>> */
    public array $messages = [];

    /** @var array<string, mixed>|null */
    public ?array $message = null;

    public ?int $openUid = null;

    public ?string $error = null;

    public string $addAddress = '';

    public string $addPassword = '';

    public bool $needsPassword = false;

    public function mount(): void
    {
        $this->boxes = Mailbox::addresses();
        if ($this->box === '' && count($this->boxes)) {
            $this->box = $this->boxes[0];
        }
        $this->reload();
    }

    public function select(string $box): void
    {
        $this->box = $box;
        $this->message = null;
        $this->openUid = null;
        $this->reload();
    }

    public function reload(): void
    {
        $this->error = null;
        $this->messages = [];
        $this->needsPassword = false;
        if ($this->box === '') {
            return;
        }
        if (! in_array($this->box, $this->boxes, true)) {
            $this->needsPassword = true;
            $this->addAddress = $this->box;

            return;
        }
        try {
            $this->messages = Mailbox::messages($this->box, 50);
        } catch (\Throwable $e) {
            $this->error = $e->getMessage();
        }
    }

    public function open(int $uid): void
    {
        try {
            $this->message = Mailbox::read($this->box, $uid);
            $this->openUid = $uid;
        } catch (\Throwable $e) {
            Notification::make()->danger()->title('İleti açılamadı')->body($e->getMessage())->send();
        }
    }

    public function addBox(): void
    {
        $address = strtolower(trim($this->addAddress));
        if (! filter_var($address, FILTER_VALIDATE_EMAIL) || $this->addPassword === '') {
            Notification::make()->danger()->title('Adres ve şifre gerekli')->send();

            return;
        }
        try {
            Mailbox::test($address, $this->addPassword);
            Mailbox::save($address, $this->addPassword);
            $this->addPassword = '';
            $this->boxes = Mailbox::addresses();
            Notification::make()->success()->title($address.' eklendi')->send();
            $this->select($address);
        } catch (\Throwable $e) {
            Notification::make()->danger()->title('Eklenemedi')->body($e->getMessage())->send();
        }
    }

    public function removeBox(): void
    {
        Mailbox::forget($this->box);
        $this->boxes = Mailbox::addresses();
        $this->box = $this->boxes[0] ?? '';
        $this->message = null;
        $this->reload();
    }
}
