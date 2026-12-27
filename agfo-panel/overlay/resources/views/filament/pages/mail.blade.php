<x-filament-panels::page>
    @if ($error !== '')
        <x-filament::section><p style="margin:0">{{ $error }}</p></x-filament::section>
    @endif
    @if (! empty($m['ready']))
        @php
            $size = fn (int $b): string => $b < 1000000 ? max(1, (int) round($b / 1000)).' KB' : number_format($b / 1000000, 1, ',', '.').' MB';
            $row = 'display:flex;gap:.75rem;flex-wrap:wrap;align-items:center';
            $line = $row.';padding:.6rem 0;border-bottom:1px solid rgb(127 127 127 / .2)';
        @endphp
        <x-filament::section heading="Sunucu">
            <dl style="display:grid;grid-template-columns:max-content 1fr;gap:.5rem 1.5rem;margin:0 0 1.25rem;overflow-wrap:anywhere">
                <dt>IMAP</dt><dd style="margin:0">{{ $m['host'] }}:993 SSL</dd>
                <dt>SMTP</dt><dd style="margin:0">{{ $m['host'] }}:587 STARTTLS</dd>
                <dt>Dışarıya gönderim</dt><dd style="margin:0">{{ $this->outLabel() }}</dd>
            </dl>
            <div style="{{ $row }}">{{ $this->domainAddAction }}{{ $this->outAction }}</div>
        </x-filament::section>

        @foreach ($m['domains'] as $x)
            <x-filament::section :heading="$x['domain']" wire:key="d-{{ $x['domain'] }}">
                @forelse ($x['accounts'] as $a)
                    <div style="{{ $line }}" wire:key="a-{{ $a['email'] }}">
                        <span style="font-weight:600;overflow-wrap:anywhere">{{ $a['email'] }}</span>
                        <span style="opacity:.7">{{ $size($a['size']) }}</span>
                        <span style="{{ $row }};margin-left:auto">
                            @if (! empty($m['webmail']))
                                <x-filament::button size="sm" icon="heroicon-o-envelope-open" x-data="{}" data-email="{{ $a['email'] }}"
                                    x-on:click="const w = window.open('about:blank', '_blank'); if (w) w.opener = null; $wire.webmail($el.dataset.email).then(u => { if (! w) return; u ? w.location.replace(u) : w.close() }, () => w && w.close())">Webmail</x-filament::button>
                            @endif
                            {{ ($this->probeAction)(['e' => $a['email']]) }}
                            {{ ($this->accountPasswordAction)(['e' => $a['email']]) }}
                            {{ ($this->accountDeleteAction)(['e' => $a['email']]) }}
                        </span>
                    </div>
                @empty
                    <p style="margin:0">Adres yok.</p>
                @endforelse
                @foreach ($x['aliases'] as $a)
                    <div style="{{ $line }}" wire:key="y-{{ $a['email'] }}">
                        <span style="overflow-wrap:anywhere">{{ $a['email'] }} → {{ implode(', ', $a['to']) }}</span>
                        <span style="margin-left:auto">{{ ($this->aliasDeleteAction)(['e' => $a['email']]) }}</span>
                    </div>
                @endforeach
                <div style="{{ $row }};margin-top:1.25rem">
                    {{ ($this->accountAddAction)(['d' => $x['domain']]) }}
                    {{ ($this->aliasAction)(['d' => $x['domain']]) }}
                    {{ ($this->dnsAction)(['d' => $x['domain']]) }}
                    @if (! $x['accounts'] && ! $x['aliases'])
                        {{ ($this->domainRemoveAction)(['d' => $x['domain']]) }}
                    @endif
                </div>
            </x-filament::section>
        @endforeach
    @endif
</x-filament-panels::page>
