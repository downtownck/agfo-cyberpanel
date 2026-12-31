<x-filament-panels::page>
    @if ($busy)
        <div wire:poll.3s="tick" style="display:none"></div>
    @endif
    @if (! $ready)
        <x-filament::section>
            <p style="margin:0">Şiir motoru kurulu değil.</p>
        </x-filament::section>
    @else
        <x-filament::section>
            <form wire:submit="translate">
                {{ $this->form }}
                <div style="margin-top:1.25rem">
                    <x-filament::button type="submit" :disabled="$busy" icon="heroicon-o-language">
                        {{ $busy ? 'Çevriliyor… '.$seconds.' sn' : 'Çevir' }}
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
