<div @if ($job) style="position:sticky;top:4.75rem;z-index:15" @else style="display:none" @endif @if ($running) wire:poll.1500ms="tick" @endif>
    @if ($job)
        @php($color = ['running' => 'rgb(245 158 11)', 'done' => 'rgb(22 163 74)', 'partial' => 'rgb(234 88 12)'][$state] ?? 'rgb(220 38 38)')
        <style>
            @keyframes agfo-bar { from { background-position: 0 0 } to { background-position: 2rem 0 } }
            .agfo-bar-live { background-image: linear-gradient(45deg, rgb(255 255 255 / .35) 25%, transparent 25%, transparent 50%, rgb(255 255 255 / .35) 50%, rgb(255 255 255 / .35) 75%, transparent 75%); background-size: 2rem 2rem; animation: agfo-bar .9s linear infinite }
            @media (prefers-reduced-motion: reduce) { .agfo-bar-live { animation: none } }
        </style>
        <x-filament::section compact>
            <div style="display:flex;gap:.75rem;align-items:center">
                <strong style="flex:1;min-width:0;overflow-wrap:anywhere">{{ $label }}</strong>
                @if ($running && $total > 1)
                    <span style="white-space:nowrap;font-variant-numeric:tabular-nums">{{ $done }} / {{ $total }}</span>
                @endif
                <x-filament::badge :color="$badge[1]">{{ $badge[0] }}</x-filament::badge>
                @unless ($running)
                    <x-filament::icon-button icon="heroicon-o-x-mark" color="gray" label="Kapat" wire:click="close" />
                @endunless
            </div>
            <div role="progressbar" aria-label="{{ $label }}" aria-valuemin="0" aria-valuemax="100" aria-valuenow="{{ $percent }}"
                style="height:.75rem;margin-top:.65rem;border-radius:999px;overflow:hidden;background:rgb(128 128 128 / .2)">
                <div @class(['agfo-bar-live' => $running]) style="height:100%;border-radius:999px;transition:width .6s;background-color:{{ $color }};width:{{ $running ? max(8, $percent) : 100 }}%"></div>
            </div>
            @if ($running && $now)
                <div style="margin-top:.5rem;font-size:.85rem;opacity:.75">{{ $now }}</div>
            @endif
            @foreach ($failed as $line)
                <div style="margin-top:.5rem;font-size:.85rem;color:rgb(185 28 28);overflow-wrap:anywhere">{{ $line }}</div>
            @endforeach
            @if ($log)
                <details style="margin-top:.5rem;font-size:.85rem" wire:ignore.self>
                    <summary style="cursor:pointer;opacity:.75">Ayrıntı</summary>
                    <pre style="margin:.5rem 0 0;max-height:14rem;overflow:auto;white-space:pre-wrap;word-break:break-word;font-size:.8rem;line-height:1.5">{{ implode("\n", array_reverse($log)) }}</pre>
                </details>
            @endif
        </x-filament::section>
    @endif
</div>
