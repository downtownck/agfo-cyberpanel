<x-filament::tabs>
    <x-filament::tabs.item tag="a" :href="\App\Filament\Pages\AiTest::getUrl()" :active="$on === 'test'">Model testi</x-filament::tabs.item>
    <x-filament::tabs.item tag="a" :href="\App\Filament\Pages\AiTest::getUrl(['tab' => 'gecmis'])" :active="$on === 'gecmis'">Geçmiş</x-filament::tabs.item>
    <x-filament::tabs.item tag="a" :href="\App\Filament\Pages\AiEditor::getUrl()" :active="$on === 'metin'">Metin düzenle</x-filament::tabs.item>
</x-filament::tabs>
