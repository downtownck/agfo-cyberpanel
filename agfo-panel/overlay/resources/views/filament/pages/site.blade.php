<x-filament-panels::page>
    @if ($error !== '' && ! $wait)
        <x-filament::section><p style="margin:0">{{ $error }}</p></x-filament::section>
    @endif
    @if ($wait)
        <div wire:poll.2s="poll"><x-filament::section><p style="margin:0">Çalışıyor…</p></x-filament::section></div>
    @endif
    @if ($s)
        @php
            $mb = fn (int $b): string => number_format($b / 1000000, 1, ',', '.').' MB';
            $grid = 'display:grid;grid-template-columns:max-content 1fr;gap:.5rem 1.5rem;margin:0 0 1.25rem;overflow-wrap:anywhere';
            $row = 'display:flex;gap:.75rem;flex-wrap:wrap;align-items:center';
        @endphp
        <x-filament::section :heading="$s['kind']">
            <dl style="{{ $grid }}">
                <dt>Adres</dt><dd style="margin:0">{{ $s['url'] }}</dd>
                <dt>Klasör</dt><dd style="margin:0">{{ $s['root'] }}</dd>
                <dt>Kullanıcı</dt><dd style="margin:0">{{ $s['user'] }}</dd>
            </dl>
            <div style="{{ $row }}">
                <x-filament::button tag="a" :href="$s['url']" target="_blank" color="gray" icon="heroicon-o-arrow-top-right-on-square">Siteyi aç</x-filament::button>
                <x-filament::button tag="a" href="/agfo/sites" color="gray" icon="heroicon-o-arrow-left">Siteler</x-filament::button>
            </div>
        </x-filament::section>

        <x-filament::section heading="PHP">
            <dl style="{{ $grid }}"><dt>Sürüm</dt><dd style="margin:0">{{ $s['php'] }}</dd></dl>
            <div style="{{ $row }}">{{ $this->phpAction }}{{ $this->restartAction }}</div>
        </x-filament::section>

        <x-filament::section heading="SSL">
            @if ($s['ssl'])
                <dl style="{{ $grid }}">
                    <dt>Adresler</dt><dd style="margin:0">{{ implode(', ', $s['ssl']['names']) }}</dd>
                    <dt>Bitiş</dt><dd style="margin:0">{{ \Illuminate\Support\Carbon::createFromTimestamp($s['ssl']['expires'], 'Europe/Istanbul')->format('d.m.Y') }} ({{ $s['ssl']['days'] }} gün)</dd>
                    <dt>Yenileme</dt><dd style="margin:0">{{ $s['ssl']['auto'] ? 'Otomatik' : 'Elle' }}</dd>
                </dl>
            @else
                <p style="margin:0 0 1.25rem">Sertifika yok.</p>
            @endif
            {{ $this->sslAction }}
        </x-filament::section>

        <x-filament::section heading="Veritabanları">
            @forelse ($s['databases'] as $db)
                <div style="{{ $row }};padding:.6rem 0;border-bottom:1px solid rgb(127 127 127 / .2)" wire:key="db-{{ $db['name'] }}">
                    <span style="font-weight:600;overflow-wrap:anywhere">{{ $db['name'] }}</span>
                    <span style="opacity:.7">{{ $db['tables'] }} tablo · {{ $mb($db['size']) }}</span>
                    <span style="{{ $row }};margin-left:auto">
                        {{ ($this->dbDumpAction)(['db' => $db['name']]) }}
                        @unless ($db['locked'])
                            {{ ($this->dbPasswordAction)(['db' => $db['name']]) }}
                            {{ ($this->dbDeleteAction)(['db' => $db['name']]) }}
                        @endunless
                    </span>
                </div>
            @empty
                <p style="margin:0">Veritabanı yok.</p>
            @endforelse
            <div style="margin-top:1.25rem">{{ $this->dbAddAction }}</div>
        </x-filament::section>
    @endif
</x-filament-panels::page>
