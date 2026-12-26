@php($old = collect(\App\Support\WpUpdates::sites($record, false))->keyBy('site'))
<div style="display:flex;flex-direction:column">
    <div style="padding-bottom:.6rem;font-size:.85rem;opacity:.75">
        {{ $record['slug'] }} · {{ $record['own'] ? 'Bizim' : 'Diğer' }}@if ($record['author']) · {{ $record['author'] }}@endif
        @if (! empty($record['main']['site'])) · Ana site {{ $record['main']['site'] }}{{ $record['main']['saved'] ? '' : ' (tahmin)' }}@endif
    </div>
    @forelse ($record['sites'] as $s)
        <div style="display:flex;justify-content:space-between;gap:1rem;padding:.5rem 0;border-top:1px solid rgba(128,128,128,.2)">
            <span style="font-weight:600;overflow-wrap:anywhere">{{ $s['site'] }}</span>
            <span style="display:flex;gap:.5rem;align-items:center;flex-wrap:wrap;justify-content:flex-end">
                {{ $s['version'] }}
                <x-filament::badge :color="! empty($s['active']) ? 'success' : 'gray'">{{ ! empty($s['active']) ? 'Etkin' : 'Kapalı' }}</x-filament::badge>
                @if ($old->has($s['site']))
                    <x-filament::badge color="warning">{{ $old[$s['site']]['why'] ?? 'Eski' }}</x-filament::badge>
                @elseif ($s['state'] === 'differs' || ($record['clash'] && $s['version'] === $record['newest_version']))
                    <x-filament::badge color="danger">İçerik farklı</x-filament::badge>
                @endif
            </span>
        </div>
    @empty
        <div style="padding:.75rem 0;border-top:1px solid rgba(128,128,128,.2)">Hiçbir sitede kurulu değil.</div>
    @endforelse
</div>
