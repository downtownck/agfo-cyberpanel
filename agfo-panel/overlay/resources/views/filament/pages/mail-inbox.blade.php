<x-filament-panels::page>
    <div style="display:grid;grid-template-columns:minmax(15rem,20rem) 1fr;gap:1.5rem;align-items:start">
        <div style="display:flex;flex-direction:column;gap:1.5rem">
            <x-filament::section heading="Kutular">
                <div style="display:flex;flex-direction:column;gap:.25rem">
                    @forelse ($boxes as $b)
                        <button type="button" wire:click="select(@js($b))"
                            style="text-align:left;padding:.45rem .7rem;border-radius:.5rem;overflow-wrap:anywhere;{{ $b === $box ? 'background:rgba(var(--primary-500),.12);font-weight:600;' : '' }}">{{ $b }}</button>
                    @empty
                        <p style="margin:0;opacity:.65">Kayıtlı kutu yok.</p>
                    @endforelse
                </div>
            </x-filament::section>

            <x-filament::section heading="Kutu ekle">
                <form wire:submit="addBox" style="display:flex;flex-direction:column;gap:.6rem">
                    <x-filament::input.wrapper>
                        <x-filament::input type="email" wire:model="addAddress" placeholder="adres@alanadi" />
                    </x-filament::input.wrapper>
                    <x-filament::input.wrapper>
                        <x-filament::input type="password" wire:model="addPassword" placeholder="Şifre" autocomplete="off" />
                    </x-filament::input.wrapper>
                    <x-filament::button type="submit" size="sm">
                        <span wire:loading.remove wire:target="addBox">Ekle</span>
                        <span wire:loading wire:target="addBox">Deneniyor…</span>
                    </x-filament::button>
                </form>
            </x-filament::section>
        </div>

        <div style="display:flex;flex-direction:column;gap:1.5rem">
            @if ($needsPassword)
                <x-filament::section>
                    <p style="margin:0">{{ $box }} için şifre kayıtlı değil. Soldan kutuyu ekleyin.</p>
                </x-filament::section>
            @elseif ($box !== '')
                <x-filament::section :heading="$box">
                    <div style="display:flex;gap:.5rem;margin-bottom:1rem">
                        <x-filament::button size="sm" color="gray" icon="heroicon-o-arrow-path" wire:click="reload">
                            <span wire:loading.remove wire:target="reload,select">Yenile</span>
                            <span wire:loading wire:target="reload,select">Yükleniyor…</span>
                        </x-filament::button>
                        <x-filament::button size="sm" color="gray" icon="heroicon-o-x-mark" wire:click="removeBox"
                            wire:confirm="Kutu panelden çıkarılacak (posta silinmez).">Panelden çıkar</x-filament::button>
                    </div>
                    @if ($error)
                        <p style="color:rgb(220 38 38);margin:0">{{ $error }}</p>
                    @endif
                    <div style="display:flex;flex-direction:column;max-height:55vh;overflow:auto">
                        @forelse ($messages as $m)
                            <button type="button" wire:click="open({{ (int) $m['uid'] }})"
                                style="text-align:left;display:grid;grid-template-columns:1fr auto;gap:.15rem 1rem;padding:.6rem .75rem;border-top:1px solid rgba(127,127,127,.15);{{ $openUid === $m['uid'] ? 'background:rgba(var(--primary-500),.10);' : '' }}">
                                <span style="{{ $m['seen'] ? '' : 'font-weight:700;' }}overflow:hidden;text-overflow:ellipsis;white-space:nowrap">{{ $m['subject'] }}</span>
                                <span style="font-size:.8rem;opacity:.65;white-space:nowrap">{{ $m['date'] }}</span>
                                <span style="font-size:.85rem;opacity:.75;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">{{ $m['from'] }}</span>
                            </button>
                        @empty
                            @unless ($error)
                                <p style="margin:0;opacity:.65">İleti yok.</p>
                            @endunless
                        @endforelse
                    </div>
                </x-filament::section>

                @if ($message)
                    <x-filament::section :heading="$message['subject']" :description="$message['from'].' · '.$message['date']">
                        @if ($message['to'])
                            <p style="margin:0 0 1rem;font-size:.85rem;opacity:.7">Kime: {{ $message['to'] }}</p>
                        @endif
                        <div style="white-space:pre-wrap;line-height:1.6;overflow-wrap:anywhere">{{ $message['body'] }}</div>
                        @if (count($message['attachments']))
                            <p style="margin:1rem 0 0;font-size:.85rem;opacity:.75">Ekler: {{ implode(', ', $message['attachments']) }}</p>
                        @endif
                    </x-filament::section>
                @endif
            @else
                <x-filament::section>
                    <p style="margin:0;opacity:.65">Soldan bir kutu ekleyin.</p>
                </x-filament::section>
            @endif
        </div>
    </div>
</x-filament-panels::page>
