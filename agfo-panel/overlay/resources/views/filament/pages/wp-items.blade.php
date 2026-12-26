<x-filament-panels::page>
    @php($counts = $this->counts())
    @livewire(\App\Livewire\WpJobBar::class, key('wp-job-bar'))
    @if ($this->error)
        <p style="margin:0;color:rgb(185 28 28)">{{ $this->error }}</p>
    @endif
    <x-filament::tabs>
        @foreach ($this::tabs() as $id => $label)
            <x-filament::tabs.item :active="$tab === $id" wire:click="openTab('{{ $id }}')" :badge="($counts[$id] ?? 0) ?: null"
                :badge-color="['updates' => 'warning', 'clash' => 'danger'][$id] ?? 'gray'">{{ $label }}</x-filament::tabs.item>
        @endforeach
    </x-filament::tabs>
    @if ($tab === 'main')
        @livewire(\App\Livewire\WpMainSites::class, key('wp-main-sites'))
    @else
        {{ $this->table }}
    @endif
    @if ($this->at)
        <p style="margin:0;font-size:.85rem;opacity:.65">Son kontrol {{ \App\Support\WpEngine::local($this->at) }}</p>
    @endif
</x-filament-panels::page>
