<x-filament-panels::page>
    @php
        $d = $this->data();
        $people = $this->people();
        $main = $d['main'] ?? [];
        $line = 'display:flex;align-items:center;gap:.6rem;width:100%;text-align:left;padding:.6rem .7rem;border-radius:.5rem;cursor:pointer';
        $on = ';background:rgb(29 78 216 / .1);font-weight:600';
        $head = 'margin:1rem 0 .35rem;font-size:.8rem;opacity:.7';
        $check = 'display:flex;align-items:center;gap:.6rem;padding:.4rem 0;cursor:pointer';
    @endphp
    @if ($error !== '')
        <p style="margin:0;color:rgb(185 28 28)">{{ $error }}</p>
    @endif
    <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,19rem),1fr));gap:1.25rem;align-items:start">
        <x-filament::section heading="Kişiler">
            @foreach ($d['owners'] ?? [] as $o)
                <div style="{{ $line }};cursor:default" wire:key="o-{{ $o }}">
                    <span style="overflow-wrap:anywhere;min-width:0">{{ $o }}</span>
                    <x-filament::badge color="success" style="margin-left:auto">Sahip</x-filament::badge>
                </div>
            @endforeach
            @foreach ($people as $mail => $p)
                @php($n = count(array_filter($p['sites'], fn ($s) => $s['on'] ?? false)))
                <button type="button" wire:click="selectPerson('{{ $mail }}')" wire:key="p-{{ $mail }}" style="{{ $line }}{{ $person === $mail ? $on : '' }}">
                    <span style="min-width:0"><span style="display:block">{{ $p['name'] }}</span><span style="display:block;font-size:.8rem;font-weight:400;opacity:.7;overflow-wrap:anywhere">{{ $mail }}</span></span>
                    @if ($n)
                        <x-filament::badge style="margin-left:auto">{{ $n }} site</x-filament::badge>
                    @endif
                </button>
            @endforeach
        </x-filament::section>

        @if ($person !== '')
            <x-filament::section :heading="$people[$person]['name'].' · Siteler'">
                <div style="display:flex;gap:.5rem;flex-wrap:wrap;margin-bottom:.75rem">{{ $this->editAction }}{{ $this->forgetAction }}</div>
                @php($other = false)
                @foreach ($d['sites'] as $row)
                    @if (! $other && ! in_array($row['domain'], $main, true))
                        @php($other = true)
                        <p style="{{ $head }}">Diğer siteler</p>
                    @endif
                    @php([$label, $color] = $this->state($row))
                    <button type="button" wire:click="selectSite('{{ $row['domain'] }}')" wire:key="s-{{ $row['domain'] }}" style="{{ $line }}{{ $site === $row['domain'] ? $on : '' }}">
                        <span style="overflow-wrap:anywhere;min-width:0">{{ $row['domain'] }}</span>
                        <x-filament::badge :color="$color" style="margin-left:auto">{{ $label }}</x-filament::badge>
                    </button>
                @endforeach
            </x-filament::section>

            @if ($site !== '')
                <x-filament::section :heading="$site.' · İzinler'" wire:key="izin-{{ $person }}-{{ $site }}">
                    @if ($this->isLocked())
                        <p style="margin:0">Kişisel site, başkasına açılmaz.</p>
                    @else
                        <p style="{{ $head }};margin-top:0">Eklentiler</p>
                        @forelse ($this->pluginRows(false) as $p)
                            <label style="{{ $check }}" wire:key="e-{{ $p['slug'] }}">
                                <x-filament::input.checkbox wire:model="plugins" value="{{ $p['slug'] }}" />
                                <span>{{ $p['name'] }}</span>
                            </label>
                        @empty
                            <p style="margin:0">Açılabilecek eklenti yok.</p>
                        @endforelse
                        <p style="{{ $head }}">İçerik</p>
                        @foreach ($d['features'] ?? [] as $k => $label)
                            <label style="{{ $check }}" wire:key="f-{{ $k }}">
                                <x-filament::input.checkbox wire:model="features" value="{{ $k }}" />
                                <span>{{ $label }}</span>
                            </label>
                        @endforeach
                        @if ($power = $this->pluginRows(true))
                            <p style="{{ $head }}">Güçlü eklentiler</p>
                            @foreach ($power as $p)
                                <label style="{{ $check }}" wire:key="g-{{ $p['slug'] }}">
                                    <x-filament::input.checkbox wire:model="plugins" value="{{ $p['slug'] }}" />
                                    <span>{{ $p['name'] }}</span>
                                </label>
                            @endforeach
                        @endif
                        <label style="display:block;margin:1rem 0"><span style="{{ $head }};display:block;margin-top:0">Bitiş tarihi (boşsa süresiz)</span>
                            <x-filament::input.wrapper><x-filament::input type="date" wire:model="until" /></x-filament::input.wrapper>
                        </label>
                        <div style="display:flex;gap:.6rem;flex-wrap:wrap">{{ $this->saveAction }}{{ $this->closeAction }}{{ $this->undoAction }}{{ $this->linkAction }}</div>
                    @endif
                </x-filament::section>
            @endif
        @endif
    </div>
    @php($pc = $this->computers())
    <x-filament::section heading="Giriş yapabilen bilgisayarlar">
        @if (! empty($pc['error']))
            <p style="margin:0 0 .75rem;color:rgb(185 28 28)">{{ $pc['error'] }}</p>
        @endif
        @foreach ($pc['rows'] as $m)
            <div style="display:flex;align-items:center;gap:.75rem;flex-wrap:wrap;padding:.5rem 0" wire:key="pc-{{ $m['id'] }}">
                <span style="min-width:0;flex:1 1 14rem"><span style="display:block">{{ $m['name'] }}</span><span style="display:block;font-size:.8rem;opacity:.7;overflow-wrap:anywhere">{{ $m['host'] }} · {{ $m['ip'] }}</span></span>
                <x-filament::badge :color="$m['blocked'] ? 'danger' : ($m['online'] ? 'success' : 'gray')">{{ $m['blocked'] ? 'Engelli' : ($m['online'] ? 'Bağlı' : 'Bağlı değil') }}</x-filament::badge>
                {{ $m['blocked'] ? ($this->unblockAction)(['id' => $m['id']]) : ($this->blockAction)(['id' => $m['id'], 'name' => $m['name']]) }}
            </div>
        @endforeach
    </x-filament::section>
    @if (! empty($d['at']))
        <p style="margin:0;font-size:.85rem;opacity:.65">Son kontrol {{ \App\Support\WpEngine::local($d['at']) }}</p>
    @endif
</x-filament-panels::page>
