<x-filament-panels::page>
    {{-- Tablo once hazirlanir: hata ve 'suruyor' bilgisi tablo okunurken belli olur. --}}
    @php($list = $this->table->toHtml())
    @if (method_exists($this, 'jobDone'))
        @livewire(\App\Livewire\WpJobBar::class, key('wp-job-bar'))
    @endif
    @if ($this->error)
        <p style="margin:0;color:rgb(185 28 28)">{{ $this->error }}</p>
    @endif
    {!! $list !!}
    @if ($this->busy ?? false)
        <p wire:poll.2s="tick" style="margin:0;font-size:.85rem;font-weight:600">Siteler kontrol ediliyor…</p>
    @endif
    @if ($this->at)
        <p style="margin:0;font-size:.85rem;opacity:.65">Son kontrol {{ \App\Support\WpEngine::local($this->at) }}</p>
    @endif
</x-filament-panels::page>
