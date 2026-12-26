<x-filament-panels::page>
    @if ($error)
        <p style="margin:0;color:rgb(185 28 28)">{{ $error }}</p>
    @endif
    {{ $this->table }}
    @if ($busy)
        <div wire:poll.4s="tick"></div>
    @endif
</x-filament-panels::page>
