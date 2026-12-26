<x-filament-panels::page>
    @if ($error)
        <p style="margin:0;color:rgb(185 28 28)">{{ $error }}</p>
    @else
        {{-- Site listesi her satira yazilmaz; liste acilirken eklenir (sayfa 1,4 MB idi). --}}
        <div x-data="{ q: '', f: 'multi', sites: @js($sites), fill(e) {
                const s = e.target.closest('select[data-sites]');
                if (! s || s.dataset.full) return;
                s.dataset.full = 1;
                const have = [...s.options].map(o => o.value);
                this.sites.filter(v => ! have.includes(v)).forEach(v => s.add(new Option(v, v)));
            } }" x-on:pointerdown.capture="fill($event)" x-on:focusin.capture="fill($event)">
            <div style="display:flex;gap:.75rem;flex-wrap:wrap;margin-bottom:1rem">
                <x-filament::input.wrapper style="flex:1 1 14rem">
                    <x-filament::input type="search" x-model="q" placeholder="Ara" aria-label="Ara" />
                </x-filament::input.wrapper>
                <x-filament::input.wrapper style="flex:0 0 14rem">
                    <x-filament::input.select x-model="f" aria-label="Göster">
                        <option value="multi">Birden çok sitede</option>
                        <option value="unsure">Emin olmadıklarım</option>
                        <option value="single">Tek sitede</option>
                        <option value="all">Tümü</option>
                    </x-filament::input.select>
                </x-filament::input.wrapper>
            </div>
            <x-filament::section>
                @foreach ($rows as $i => $row)
                    @php $multi = count($row['at']) > 1; @endphp
                    <div wire:key="ms-{{ $row['slug'] }}"
                        x-show="(f === 'all' || (f === 'multi' && {{ $multi ? 'true' : 'false' }}) || (f === 'single' && {{ $multi ? 'false' : 'true' }}) || (f === 'unsure' && {{ $row['state'] === 'unsure' ? 'true' : 'false' }})) && @js(mb_strtolower($row['name'].' '.$row['slug'])).includes(q.toLowerCase())"
                        style="padding:.85rem 0;border-bottom:1px solid rgb(128 128 128 / .2)">
                        <div style="display:flex;gap:1rem;align-items:center;flex-wrap:wrap">
                            <div style="flex:1 1 18rem;min-width:0">
                                <div style="font-weight:600">{{ $row['name'] }} <span style="font-weight:400;opacity:.65">{{ $row['version'] }}</span></div>
                                <div style="font-size:.8rem;opacity:.75;margin-top:.2rem;overflow-wrap:anywhere">
                                    {{ implode(', ', array_map(fn ($s) => $s['site'].($s['active'] ? '' : ' (kapalı)'), $row['at'])) }}
                                </div>
                            </div>
                            <div style="flex:0 0 7rem">
                                <x-filament::badge :color="['saved' => 'success', 'sure' => 'gray', 'unsure' => 'warning'][$row['state']]">
                                    {{ ['saved' => 'Kayıtlı', 'sure' => 'Tahmin', 'unsure' => 'Emin değilim'][$row['state']] }}
                                </x-filament::badge>
                            </div>
                            <x-filament::input.wrapper prefix="Geliştirme" style="flex:0 0 17rem">
                                <x-filament::input.select data-sites wire:model="dev.{{ $i }}" aria-label="{{ $row['name'] }} geliştirme sitesi">
                                    <option value="">Yok</option>
                                    @if (($dev[$i] ?? '') !== '')
                                        <option value="{{ $dev[$i] }}">{{ $dev[$i] }}</option>
                                    @endif
                                </x-filament::input.select>
                            </x-filament::input.wrapper>
                            <x-filament::input.wrapper prefix="Canlı" style="flex:0 0 15rem">
                                <x-filament::input.select data-sites wire:model="main.{{ $i }}" aria-label="{{ $row['name'] }} canlı site">
                                    <option value="{{ $main[$i] ?? '' }}">{{ $main[$i] ?? '' }}</option>
                                </x-filament::input.select>
                            </x-filament::input.wrapper>
                        </div>
                    </div>
                @endforeach
            </x-filament::section>
            <div style="margin-top:1rem;text-align:right">
                <x-filament::button wire:click="save" icon="heroicon-o-check">Kaydet</x-filament::button>
            </div>
        </div>
    @endif
</x-filament-panels::page>
