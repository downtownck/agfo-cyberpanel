<x-filament-panels::page>
    @include('filament.pages.ai-tabs', ['on' => 'metin'])
    @if (! $ready)
        <x-filament::section>
            <p style="margin:0 0 1rem">AI Manager bağlantısı yok.</p>
            <x-filament::button tag="a" :href="\App\Filament\Pages\AiConnection::getUrl()">AI Bağlantısı</x-filament::button>
        </x-filament::section>
    @else
        @if ($loadError)
            <x-filament::section>
                <p style="color:rgb(220 38 38);margin:0">{{ $loadError }}</p>
            </x-filament::section>
        @endif

        <x-filament::section heading="Metin">
            <form wire:submit="transform">
                {{ $this->form }}
                <div style="margin-top:1.25rem">
                    <x-filament::button type="submit" icon="heroicon-o-sparkles">
                        <span wire:loading.remove wire:target="transform">Dönüştür</span>
                        <span wire:loading wire:target="transform">Çalışıyor…</span>
                    </x-filament::button>
                </div>
            </form>
        </x-filament::section>

        @if ($result !== '')
            <x-filament::section heading="Sonuç" :description="$resultMeta">
                <div style="white-space:pre-wrap;line-height:1.6">{{ $result }}</div>
                <div style="display:flex;gap:.75rem;flex-wrap:wrap;margin-top:1.25rem">
                    <x-filament::button wire:click="useResult" icon="heroicon-o-arrow-up-on-square">Metne al</x-filament::button>
                    <x-filament::button color="gray" icon="heroicon-o-clipboard"
                        x-data
                        x-on:click="navigator.clipboard.writeText($wire.result)">Kopyala</x-filament::button>
                </div>
            </x-filament::section>
        @endif

        <x-filament::section heading="Sohbet">
            @foreach ($messages as $m)
                <div style="margin-bottom:1rem">
                    <div style="font-weight:600;margin-bottom:.25rem">{{ $m['role'] === 'user' ? 'Siz' : 'AI' }}</div>
                    <div style="white-space:pre-wrap;line-height:1.6">{{ $m['content'] }}</div>
                </div>
            @endforeach
            <form wire:submit="ask">
                {{ $this->chatForm }}
                <div style="display:flex;gap:.75rem;margin-top:1rem">
                    <x-filament::button type="submit" icon="heroicon-o-chat-bubble-left-right">
                        <span wire:loading.remove wire:target="ask">Sor</span>
                        <span wire:loading wire:target="ask">Yanıt bekleniyor…</span>
                    </x-filament::button>
                    @if (count($messages))
                        <x-filament::button color="gray" wire:click="clearChat" type="button">Temizle</x-filament::button>
                    @endif
                </div>
            </form>
        </x-filament::section>
    @endif
</x-filament-panels::page>
