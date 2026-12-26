<x-filament-panels::page>
    {{-- Tablo once hazirlanir: hata ve 'suruyor' bilgisi tablo okunurken belli olur. --}}
    @php($list = $this->table->toHtml())
    @if ($this->error)
        <p style="margin:0;color:rgb(185 28 28)">{{ $this->error }}</p>
    @endif
    {!! $list !!}
    @if ($this->busy)
        <div wire:poll.4s="tick"></div>
    @endif
</x-filament-panels::page>
