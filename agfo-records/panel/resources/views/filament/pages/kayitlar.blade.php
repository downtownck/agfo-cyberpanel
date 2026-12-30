<x-filament-panels::page>
    @php
        $v = fn (string $f): string => asset($f).'?v='.@filemtime(public_path($f));
    @endphp
    <link rel="stylesheet" href="{{ $v('css/agfo/kayitlar.css') }}">
    <div wire:ignore class="ak" data-js="{{ $v('js/agfo/kayitlar-ekran.js') }}|{{ $v('js/agfo/kayitlar.js') }}" data-csrf="{{ csrf_token() }}"
        x-data="{
            end: null, gone: false,
            async init() {
                for (const src of $el.dataset.js.split('|')) {
                    await new Promise((ok, no) => { const s = document.createElement('script'); s.src = src; s.onload = ok; s.onerror = no; document.head.appendChild(s); });
                }
                if (! this.gone) { this.end = window.AGFOKayitlar($el, { panel: true, api: '/admin/kayitlar/veri/', headers: { 'X-CSRF-TOKEN': $el.dataset.csrf } }); }
            },
            destroy() { this.gone = true; if (this.end) { this.end(); } },
        }"><div class="empty">Yükleniyor</div></div>
</x-filament-panels::page>
