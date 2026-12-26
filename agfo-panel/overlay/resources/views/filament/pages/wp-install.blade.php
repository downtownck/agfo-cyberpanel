<x-filament-panels::page>
    @livewire(\App\Livewire\WpJobBar::class, key('wp-job-bar'))
    @if ($error)
        <p style="margin:0;color:rgb(185 28 28)">{{ $error }}</p>
    @endif
    <x-filament::tabs>
        @foreach ($this::TABS as $id => $label)
            <x-filament::tabs.item :active="$tab === $id" wire:click="openTab('{{ $id }}')">{{ $label }}</x-filament::tabs.item>
        @endforeach
    </x-filament::tabs>
    {{ $this->table }}
</x-filament-panels::page>
