<x-filament-panels::page>
    @include('filament.pages.ai-tabs', ['on' => $tab])
    @if ($tab === 'gecmis')
        {{ $this->table }}
    @else
        <div wire:ignore id="ait" data-csrf="{{ csrf_token() }}">
            <link rel="stylesheet" href="{{ asset('css/agfo/ai-test.css') }}?v={{ @filemtime(public_path('css/agfo/ai-test.css')) }}">
            <script type="application/json" id="ait-old">{!! json_encode($old, JSON_HEX_TAG | JSON_HEX_AMP | JSON_UNESCAPED_UNICODE) !!}</script>
            <div class="ait-top">
                <div class="ait-box">
                    <label for="ait-q">Soru</label>
                    <textarea id="ait-q" rows="9"></textarea>
                    <label for="ait-s">Sistem talimatı</label>
                    <textarea id="ait-s" rows="2"></textarea>
                    <div class="ait-row">
                        <label>Yanıt sınırı
                            <select id="ait-max"><option value="1000">1.000 token</option><option value="4000" selected>4.000 token</option><option value="8000">8.000 token</option><option value="16000">16.000 token</option><option value="32000">32.000 token</option></select>
                        </label>
                        <label>Düşünme
                            <select id="ait-e"><option value="">Model varsayılanı</option><option value="low">Düşük</option><option value="medium" selected>Orta</option><option value="high">Yüksek</option></select>
                        </label>
                    </div>
                </div>
                <div class="ait-box">
                    <div class="ait-row">
                        <input id="ait-f" type="search" placeholder="Model ara" aria-label="Model ara" autocomplete="off">
                        <select id="ait-p" aria-label="Sağlayıcı"><option value="">Bütün sağlayıcılar</option></select>
                    </div>
                    <div id="ait-list" class="ait-list">Yükleniyor…</div>
                    <p id="ait-err" class="ait-bad" hidden></p>
                </div>
            </div>
            <div class="ait-bar">
                <div id="ait-sel" class="ait-sel"></div>
                <x-filament::button id="ait-go" icon="heroicon-o-play" type="button">Sına</x-filament::button>
            </div>
            <div id="ait-out" class="ait-out"></div>
            <script src="{{ asset('js/agfo/ai-test.js') }}?v={{ @filemtime(public_path('js/agfo/ai-test.js')) }}"></script>
        </div>
    @endif
</x-filament-panels::page>
