<x-filament-panels::page>
    @if ($error)
        <p style="margin:0;color:rgb(185 28 28)">{{ $error }}</p>
    @else
        <form wire:submit="save">
            {{ $this->form }}
            <div style="margin-top:1.25rem">
                <x-filament::button type="submit" icon="heroicon-o-paper-airplane">
                    <span wire:loading.remove wire:target="save">Siteye gönder</span>
                    <span wire:loading wire:target="save">Gönderiliyor…</span>
                </x-filament::button>
            </div>
        </form>
    @endif
</x-filament-panels::page>
