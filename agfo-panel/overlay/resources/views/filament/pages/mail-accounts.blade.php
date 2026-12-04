<x-filament-panels::page>
    @if (! $ready)
        <x-filament::section>
            <p style="margin:0">Mail Gate bağlantısı yok.</p>
        </x-filament::section>
    @else
        @if ($error)
            <x-filament::section>
                <p style="color:rgb(220 38 38);margin:0">{{ $error }}</p>
            </x-filament::section>
        @endif

        <x-filament::section heading="Yeni hesap">
            <form wire:submit="create">
                {{ $this->form }}
                <div style="margin-top:1.25rem">
                    <x-filament::button type="submit" icon="heroicon-o-plus">
                        <span wire:loading.remove wire:target="create">Hesap aç</span>
                        <span wire:loading wire:target="create">Açılıyor…</span>
                    </x-filament::button>
                </div>
            </form>
            @if ($newPassword)
                <div style="margin-top:1rem;padding:.75rem 1rem;border-radius:.5rem;background:rgba(22,163,74,.1)">
                    <strong>{{ $newAddress }}</strong> · şifre:
                    <code style="user-select:all">{{ $newPassword }}</code>
                    <x-filament::button size="xs" color="gray" icon="heroicon-o-clipboard" x-data x-on:click="navigator.clipboard.writeText(@js($newPassword))">Kopyala</x-filament::button>
                    <x-filament::button size="xs" color="gray" wire:click="$set('newPassword', null)">Kapat</x-filament::button>
                </div>
            @endif
        </x-filament::section>

        <x-filament::section :heading="'Hesaplar ('.count($this->visibleUsers()).')'">
            <div style="display:flex;gap:.5rem;flex-wrap:wrap;margin-bottom:1rem">
                <x-filament::button size="sm" :color="$filter === '' ? 'primary' : 'gray'" wire:click="$set('filter', '')">Tümü</x-filament::button>
                @foreach ($domains as $d)
                    <x-filament::button size="sm" :color="$filter === $d ? 'primary' : 'gray'" wire:click="$set('filter', @js($d))">{{ $d }}</x-filament::button>
                @endforeach
                <x-filament::button size="sm" color="gray" icon="heroicon-o-arrow-path" wire:click="load">Yenile</x-filament::button>
            </div>
            <div style="display:flex;flex-direction:column">
                @forelse ($this->visibleUsers() as $u)
                    <div style="display:flex;justify-content:space-between;align-items:center;gap:1rem;padding:.6rem 0;border-top:1px solid rgba(127,127,127,.15)">
                        <div style="font-weight:600">{{ $u }}</div>
                        <div style="display:flex;gap:.5rem;align-items:center">
                            @if ($pwFor === $u)
                                <x-filament::input.wrapper>
                                    <x-filament::input type="password" wire:model="pwValue" placeholder="Boş: otomatik" />
                                </x-filament::input.wrapper>
                                <x-filament::button size="sm" wire:click="savePassword">Kaydet</x-filament::button>
                                <x-filament::button size="sm" color="gray" wire:click="$set('pwFor', null)">Vazgeç</x-filament::button>
                            @else
                                <x-filament::button size="sm" color="gray" icon="heroicon-o-inbox" tag="a" :href="\App\Filament\Pages\MailInbox::getUrl(['box' => $u])">Gelen</x-filament::button>
                                <x-filament::button size="sm" color="gray" icon="heroicon-o-key" wire:click="startPassword(@js($u))">Şifre</x-filament::button>
                                @unless (in_array($u, $protected, true))
                                    <x-filament::button size="sm" color="danger" icon="heroicon-o-trash"
                                        wire:click="delete(@js($u))"
                                        wire:confirm="{{ $u }} ve içindeki tüm postalar kalıcı olarak silinecek. Emin misiniz?">Sil</x-filament::button>
                                @endunless
                            @endif
                        </div>
                    </div>
                @empty
                    <p style="margin:0;opacity:.65">Hesap yok.</p>
                @endforelse
            </div>
        </x-filament::section>
    @endif
</x-filament-panels::page>
