<x-filament-panels::page>
    <x-filament::tabs>
        <x-filament::tabs.item tag="a" href="?tab=anahtar" :active="$tab !== 'site'">Sağlayıcılar</x-filament::tabs.item>
        <x-filament::tabs.item tag="a" href="?tab=site" :active="$tab === 'site'">Siteler</x-filament::tabs.item>
    </x-filament::tabs>
    {{ $this->table }}
</x-filament-panels::page>
