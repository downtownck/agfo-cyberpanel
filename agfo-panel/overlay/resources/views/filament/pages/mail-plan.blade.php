@php($label = ['keep' => 'Tamam', 'add' => 'Eklenecek', 'change' => 'Değişecek', 'remove' => 'Silinecek', 'pending' => 'Bilgi eksik'])
@php($color = ['keep' => '#15803d', 'add' => '#1d4ed8', 'change' => '#b45309', 'remove' => '#b91c1c', 'pending' => '#6b7280'])
<div>
    @unless ($here)
        <p style="margin:0 0 .75rem;font-weight:600">DNS bu sunucudan yönetilmiyor. Kayıtlar elle girilmeli.</p>
    @endunless
    @foreach ($rows as $r)
        <div style="padding:.6rem 0;border-top:1px solid rgb(127 127 127 / .2);overflow-wrap:anywhere">
            <div style="display:flex;gap:.6rem;flex-wrap:wrap"><strong style="color:{{ $color[$r['action']] }}">{{ $label[$r['action']] }}</strong><strong>{{ $r['type'] }}</strong><span>{{ $r['name'] }}</span></div>
            @if ($r['current'] !== '' && $r['action'] !== 'keep')
                <div style="opacity:.6;text-decoration:line-through;font-size:.85em">{{ $r['current'] }}</div>
            @endif
            @if ($r['desired'] !== '')
                <code style="user-select:all;font-size:.85em">{{ $r['desired'] }}</code>
            @elseif ($r['action'] === 'pending')
                <div style="opacity:.7;font-size:.85em">{{ $r['note'] }}</div>
            @endif
        </div>
    @endforeach
</div>
