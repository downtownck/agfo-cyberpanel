<x-filament-panels::page>
    @php($states = \App\Filament\Pages\WpJobs::STATES)
    @php($kinds = \App\Filament\Pages\WpJobs::KINDS)
    @if ($error)
        <p style="margin:0;color:rgb(185 28 28)">{{ $error }}</p>
    @endif
    @if ($detail)
        <div @if (($detail['state'] ?? '') === 'running') wire:poll.3s @endif>
            <x-filament::section>
                <x-slot name="heading">
                    <span style="display:flex;gap:.75rem;align-items:center">
                        {{ $kinds[$detail['kind'] ?? ''] ?? ($detail['kind'] ?? 'İş') }} {{ $detail['slug'] ?? '' }}
                        <x-filament::badge :color="$states[$detail['state'] ?? ''][1] ?? 'gray'">{{ $states[$detail['state'] ?? ''][0] ?? '?' }}</x-filament::badge>
                    </span>
                </x-slot>
                <pre style="margin:0;max-height:50vh;overflow:auto;white-space:pre-wrap;word-break:break-word;font-size:.8rem;line-height:1.5">{{ implode("\n", array_reverse(\App\Support\WpEngine::localLog(array_slice($detail['log'] ?? [], -400), $detail['started'] ?? null))) ?: 'Başlıyor…' }}</pre>
            </x-filament::section>
        </div>
    @endif
    <x-filament::section>
        @forelse ($jobs as $j)
            <button type="button" wire:key="{{ $j['id'] }}" wire:click="open('{{ $j['id'] }}')"
                style="display:flex;width:100%;justify-content:space-between;gap:1rem;padding:.6rem 0;text-align:left;border-top:1px solid rgba(128,128,128,.2)">
                <span><strong>{{ $kinds[$j['kind']] ?? $j['kind'] }}</strong> {{ $j['slug'] ?? '' }}</span>
                <span style="display:flex;gap:.75rem;align-items:center;white-space:nowrap">
                    <span style="opacity:.65">{{ \App\Support\WpEngine::local($j['started']) }}</span>
                    <x-filament::badge :color="$states[$j['state']][1] ?? 'gray'">{{ $states[$j['state']][0] ?? $j['state'] }}</x-filament::badge>
                </span>
            </button>
        @empty
            <p style="margin:0">İş yok.</p>
        @endforelse
    </x-filament::section>
</x-filament-panels::page>
