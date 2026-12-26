<x-filament-panels::page>
    @livewire(\App\Livewire\WpJobBar::class, key('wp-job-bar'))
    @if ($error)
        <p style="margin:0;color:rgb(185 28 28)">{{ $error }}</p>
    @endif
    @php($counts = $this->counts())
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
    @if ($at)
        <p style="margin:0;font-size:.85rem;opacity:.65">Son kontrol {{ \App\Support\WpEngine::local($at) }}</p>
    @endif
</x-filament-panels::page>
