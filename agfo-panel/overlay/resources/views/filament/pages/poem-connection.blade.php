<x-filament-panels::page>
    <x-filament::section>
        <form wire:submit="save">
            {{ $this->form }}

            <div style="display:flex;gap:.75rem;flex-wrap:wrap;margin-top:1.5rem">
                <x-filament::button type="submit">Kaydet</x-filament::button>
                <x-filament::button color="gray" wire:click="check" type="button">Bağlantıyı dene</x-filament::button>
                @if ($this->tokenPageUrl())
                    <x-filament::button color="gray" tag="a" :href="$this->tokenPageUrl()" target="_blank" icon="heroicon-o-key">Anahtar oluştur</x-filament::button>
                @endif
            </div>
        </form>
    </x-filament::section>

    @if ($status)
        <x-filament::section heading="Durum">
            <dl style="display:grid;grid-template-columns:max-content 1fr;gap:.5rem 1.5rem;margin:0">
                @foreach ($status as $label => $value)
                    <dt style="font-weight:600">{{ $label }}</dt>
                    <dd style="margin:0">{{ $value }}</dd>
                @endforeach
            </dl>
        </x-filament::section>
    @elseif ($error)
        <x-filament::section heading="Durum">
            <p style="color:rgb(220 38 38);margin:0">{{ $error }}</p>
        </x-filament::section>
    @endif
</x-filament-panels::page>
