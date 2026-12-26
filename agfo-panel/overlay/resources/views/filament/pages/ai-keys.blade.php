<x-filament-panels::page>
    <x-filament::tabs>
        <x-filament::tabs.item tag="a" href="?tab=anahtar" :active="$tab === 'anahtar'">Sağlayıcılar</x-filament::tabs.item>
        <x-filament::tabs.item tag="a" href="?tab=site" :active="$tab === 'site'">Siteler</x-filament::tabs.item>
        <x-filament::tabs.item tag="a" href="?tab=uygulama" :active="$tab === 'uygulama'">Uygulamalar</x-filament::tabs.item>
    </x-filament::tabs>
    {{ $this->table }}
</x-filament-panels::page>
