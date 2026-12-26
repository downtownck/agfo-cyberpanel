<div style="display:flex;flex-direction:column">
    @foreach ($record['sites'] as $s)
        <div style="display:flex;justify-content:space-between;gap:1rem;padding:.5rem 0;border-top:1px solid rgba(128,128,128,.2)">
            <span style="font-weight:600">{{ $s['site'] }}</span>
            <span style="display:flex;gap:.5rem;align-items:center">
                {{ $s['version'] }}
                <x-filament::badge :color="! empty($s['active']) ? 'success' : 'gray'">{{ ! empty($s['active']) ? 'Etkin' : 'Kapalı' }}</x-filament::badge>
                @if ($s['state'] === 'older')
                    <x-filament::badge color="warning">Eski</x-filament::badge>
                @elseif ($s['state'] === 'newer')
                    <x-filament::badge color="info">Daha yeni</x-filament::badge>
                @elseif ($s['state'] === 'differs')
                    <x-filament::badge color="danger">İçerik farklı</x-filament::badge>
                @endif
            </span>
        </div>
    @endforeach
</div>
