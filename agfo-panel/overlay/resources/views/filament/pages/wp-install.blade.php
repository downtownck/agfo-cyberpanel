<x-filament-panels::page>
    {{-- Tablo once hazirlanir: hata ve 'suruyor' bilgisi tablo okunurken belli olur. --}}
    @php($list = $this->table->toHtml())
    @livewire(\App\Livewire\WpJobBar::class, key('wp-job-bar'))
    @if ($this->error)
        <p style="margin:0;color:rgb(185 28 28)">{{ $this->error }}</p>
    @endif
    <x-filament::tabs>
        @foreach ($this::TABS as $id => $label)
            <x-filament::tabs.item :active="$tab === $id" wire:click="openTab('{{ $id }}')">{{ $label }}</x-filament::tabs.item>
        @endforeach
    </x-filament::tabs>
    {!! $list !!}
</x-filament-panels::page>
