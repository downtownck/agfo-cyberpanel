<div class="agfo-tema" x-data="{ acik: false, tema: window.agfoTema() }" x-on:keydown.escape="acik = false" x-on:click.outside="acik = false">
    <button type="button" x-on:click="acik = ! acik" x-bind:aria-expanded="acik" aria-haspopup="true" aria-label="Tema" title="Tema">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 3a9 9 0 1 0 0 18c1.2 0 1.9-.9 1.9-1.9 0-1.3-1-1.7-1-2.8 0-.9.7-1.5 1.7-1.5H17a4 4 0 0 0 4-4C21 6.400 17 3 12 3Z"/><circle cx="7.500" cy="11.500" r="1"/><circle cx="10.500" cy="7.500" r="1"/><circle cx="15" cy="8" r="1"/></svg>
    </button>
    <div class="agfo-tema-liste" role="menu" x-show="acik" x-cloak>
        @foreach (\App\Support\Tema::LISTE as $k => [$ad, $renk])
            <button type="button" role="menuitemradio" x-bind:aria-checked="tema === '{{ $k }}'" x-on:click="tema = window.agfoTema('{{ $k }}'); acik = false"><i style="background: {{ $renk }}"></i>{{ $ad }}</button>
        @endforeach
    </div>
</div>
