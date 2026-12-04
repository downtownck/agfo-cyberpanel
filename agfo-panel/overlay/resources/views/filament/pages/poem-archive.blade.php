<x-filament-panels::page>
    @if (! $ready)
        <x-filament::section>
            <p style="margin:0 0 1rem">Poem Translator bağlantısı yok.</p>
            <x-filament::button tag="a" :href="\App\Filament\Pages\PoemConnection::getUrl()">Şiir Bağlantısı</x-filament::button>
        </x-filament::section>
    @else
        <div style="display:grid;grid-template-columns:minmax(16rem,22rem) 1fr;gap:1.5rem;align-items:start">
            <x-filament::section heading="Şiirler">
                <form wire:submit="load" style="display:flex;gap:.5rem;margin-bottom:1rem">
                    <x-filament::input.wrapper style="flex:1">
                        <x-filament::input type="search" wire:model="search" placeholder="Ara" />
                    </x-filament::input.wrapper>
                    <x-filament::button type="submit" color="gray" icon="heroicon-o-magnifying-glass" />
                </form>
                @if ($error)
                    <p style="color:rgb(220 38 38);margin:0">{{ $error }}</p>
                @endif
                <div style="display:flex;flex-direction:column;gap:.25rem;max-height:60vh;overflow:auto">
                    @forelse ($items as $it)
                        <button type="button" wire:click="open({{ (int) $it['id'] }})"
                            style="text-align:left;padding:.5rem .75rem;border-radius:.5rem;{{ (int) $it['id'] === $poemId ? 'background:rgba(var(--primary-500),.12);' : '' }}">
                            <div style="font-weight:600">{{ $it['title'] ?: ('#'.$it['id']) }}</div>
                            <div style="font-size:.8rem;opacity:.65">#{{ $it['id'] }} · {{ $it['vezin'] }} · v{{ $it['current_version'] }} · {{ $it['updated_at'] }}</div>
                        </button>
                    @empty
                        <p style="margin:0;opacity:.65">Kayıt yok.</p>
                    @endforelse
                </div>
            </x-filament::section>

            <div style="display:flex;flex-direction:column;gap:1.5rem">
                @if ($current)
                    <x-filament::section :heading="($current['title'] ?? '') ?: ('#'.$poemId)" :description="'#'.$poemId.' · v'.$versionNo.' · '.($current['vezin'] ?? '')">
                        <div style="white-space:pre-wrap;line-height:1.8;font-size:1.05rem">{{ $body }}</div>
                        <div style="margin-top:1.25rem">
                            <x-filament::button color="gray" icon="heroicon-o-clipboard" x-data x-on:click="navigator.clipboard.writeText($wire.body)">Kopyala</x-filament::button>
                        </div>
                    </x-filament::section>

                    <x-filament::section heading="Sohbet">
                        @if ($reply !== '')
                            <div style="white-space:pre-wrap;line-height:1.6;margin-bottom:1rem">{{ $reply }}</div>
                        @endif
                        <form wire:submit="ask">
                            <x-filament::input.wrapper>
                                <textarea wire:model="message" rows="3" maxlength="4000" class="fi-input" style="width:100%;padding:.5rem .75rem;background:transparent" placeholder="Şiir hakkında sorun ya da değişiklik isteyin"></textarea>
                            </x-filament::input.wrapper>
                            <div style="margin-top:1rem">
                                <x-filament::button type="submit" icon="heroicon-o-chat-bubble-left-right">
                                    <span wire:loading.remove wire:target="ask">Gönder</span>
                                    <span wire:loading wire:target="ask">Yanıt bekleniyor…</span>
                                </x-filament::button>
                            </div>
                        </form>
                    </x-filament::section>
                @else
                    <x-filament::section>
                        <p style="margin:0;opacity:.65">Soldan bir şiir seçin.</p>
                    </x-filament::section>
                @endif
            </div>
        </div>
    @endif
</x-filament-panels::page>
