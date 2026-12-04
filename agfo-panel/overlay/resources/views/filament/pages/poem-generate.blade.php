<x-filament-panels::page>
    @if (! $ready)
        <x-filament::section>
            <p style="margin:0 0 1rem">Poem Translator bağlantısı yok.</p>
            <x-filament::button tag="a" :href="\App\Filament\Pages\PoemConnection::getUrl()">Şiir Bağlantısı</x-filament::button>
        </x-filament::section>
    @else
        <x-filament::section>
            <form wire:submit="generate">
                {{ $this->form }}
                <div style="margin-top:1.25rem">
                    <x-filament::button type="submit" icon="heroicon-o-sparkles">
                        <span wire:loading.remove wire:target="generate">Şiir üret</span>
                        <span wire:loading wire:target="generate">Üretiliyor…</span>
                    </x-filament::button>
                </div>
            </form>
        </x-filament::section>

        @if ($poem !== '')
            <x-filament::section heading="Şiir" :description="$meta">
                <div style="white-space:pre-wrap;line-height:1.8;font-size:1.05rem">{{ $poem }}</div>
                <div style="display:flex;gap:.75rem;flex-wrap:wrap;margin-top:1.25rem">
                    <x-filament::button color="gray" icon="heroicon-o-clipboard" x-data x-on:click="navigator.clipboard.writeText($wire.poem)">Kopyala</x-filament::button>
                    <x-filament::button color="gray" icon="heroicon-o-language" tag="a" :href="\App\Filament\Pages\PoemTranslate::getUrl()">Çeviri</x-filament::button>
                    @if ($poemId)
                        <x-filament::button color="gray" icon="heroicon-o-archive-box" tag="a" :href="\App\Filament\Pages\PoemArchive::getUrl(['poem' => $poemId])">Arşivde aç</x-filament::button>
                    @endif
                </div>
            </x-filament::section>
        @endif
    @endif
</x-filament-panels::page>
