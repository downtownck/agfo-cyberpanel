<x-filament-panels::page>
    @include('filament.pages.ai-tabs', ['on' => 'metin'])
    @if (! $ready)
        <x-filament::section>
            <p style="margin:0 0 1rem">Varsayılan modelin anahtarı yok.</p>
            <x-filament::button tag="a" :href="\App\Filament\Pages\AiKeysPage::getUrl()">AI Anahtarları</x-filament::button>
        </x-filament::section>
    @else
        <div style="display:grid;gap:1.5rem" x-data="{
            busy: '',
            async go(kind) {
                if (this.busy) return;
                this.busy = kind;
                try {
                    const id = await $wire.prepare(kind);
                    if (! id) return;
                    try {
                        const r = await fetch(@js(url('/admin/ai-metin')), { method: 'POST', credentials: 'same-origin', headers: { 'Content-Type': 'application/json', 'Accept': 'application/json', 'X-CSRF-TOKEN': @js(csrf_token()) }, body: JSON.stringify({ id }) });
                        await r.text();
                    } catch (e) {}
                    await $wire.finish(kind, id);
                } finally { this.busy = ''; }
            }
        }">
            <x-filament::section heading="Metin">
                <form x-on:submit.prevent="go('metin')">
                    {{ $this->form }}
                    <div style="margin-top:1.25rem">
                        <x-filament::button type="submit" icon="heroicon-o-sparkles" x-bind:disabled="busy !== ''">
                            <span x-text="busy === 'metin' ? 'Çalışıyor…' : 'Dönüştür'">Dönüştür</span>
                        </x-filament::button>
                    </div>
                </form>
            </x-filament::section>

            @if ($result !== '')
                <x-filament::section heading="Sonuç" :description="$resultMeta">
                    <div style="white-space:pre-wrap;line-height:1.6;overflow-wrap:anywhere">{{ $result }}</div>
                    <div style="display:flex;gap:.75rem;flex-wrap:wrap;margin-top:1.25rem">
                        <x-filament::button wire:click="useResult" icon="heroicon-o-arrow-up-on-square">Metne al</x-filament::button>
                        <x-filament::button color="gray" icon="heroicon-o-clipboard" x-on:click="navigator.clipboard.writeText($wire.result)">Kopyala</x-filament::button>
                    </div>
                </x-filament::section>
            @endif

            <x-filament::section heading="Sohbet">
                @foreach ($messages as $m)
                    <div style="margin-bottom:1rem">
                        <div style="font-weight:600;margin-bottom:.25rem">{{ $m['role'] === 'user' ? 'Siz' : 'AI' }}</div>
                        <div style="white-space:pre-wrap;line-height:1.6;overflow-wrap:anywhere">{{ $m['content'] }}</div>
                    </div>
                @endforeach
                <form x-on:submit.prevent="go('sohbet')">
                    {{ $this->chatForm }}
                    <div style="display:flex;gap:.75rem;margin-top:1rem">
                        <x-filament::button type="submit" icon="heroicon-o-chat-bubble-left-right" x-bind:disabled="busy !== ''">
                            <span x-text="busy === 'sohbet' ? 'Yanıt bekleniyor…' : 'Sor'">Sor</span>
                        </x-filament::button>
                        @if (count($messages))
                            <x-filament::button color="gray" wire:click="clearChat" type="button">Temizle</x-filament::button>
                        @endif
                    </div>
                </form>
            </x-filament::section>
        </div>
    @endif
</x-filament-panels::page>
