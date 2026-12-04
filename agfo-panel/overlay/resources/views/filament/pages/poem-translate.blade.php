<x-filament-panels::page>
    @if (! $ready)
        <x-filament::section>
            <p style="margin:0 0 1rem">Poem Translator bağlantısı yok.</p>
            <x-filament::button tag="a" :href="\App\Filament\Pages\PoemConnection::getUrl()">Şiir Bağlantısı</x-filament::button>
        </x-filament::section>
    @else
        <x-filament::section>
            <form wire:submit="translate">
                {{ $this->form }}
                <div style="margin-top:1.25rem">
                    <x-filament::button type="submit" icon="heroicon-o-language">
                        <span wire:loading.remove wire:target="translate">Çevir</span>
                        <span wire:loading wire:target="translate">Çevriliyor…</span>
                    </x-filament::button>
                </div>
            </form>
        </x-filament::section>

        @if (count($pairs))
            <x-filament::section heading="Çeviri" :description="$meta">
                <div style="display:grid;grid-template-columns:1fr 1fr;gap:.35rem 2rem;line-height:1.7">
                    @foreach ($pairs as $p)
                        <div style="opacity:.7">{{ $p['s'] !== '' ? $p['s'] : ' ' }}</div>
                        <div>{{ $p['t'] !== '' ? $p['t'] : ' ' }}</div>
                    @endforeach
                </div>
                <div style="margin-top:1.25rem">
                    <x-filament::button color="gray" icon="heroicon-o-clipboard" x-data
                        x-on:click="navigator.clipboard.writeText(@js($this->translationText()))">Kopyala</x-filament::button>
                </div>
            </x-filament::section>
        @endif
    @endif
</x-filament-panels::page>
