@if (count($lines))
    <pre style="margin:0;max-height:60vh;overflow:auto;white-space:pre-wrap;word-break:break-word;font-size:.8rem;line-height:1.5">{{ implode("\n", $lines) }}</pre>
@else
    <p style="margin:0">Kayıt yok.</p>
@endif
