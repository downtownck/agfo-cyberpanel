@foreach ($rows as $r)
    <div style="padding:.6rem 0;border-bottom:1px solid rgb(127 127 127 / .2);overflow-wrap:anywhere">
        <div><strong>{{ $r['type'] }}</strong> · {{ $r['name'] }}</div>
        <code style="user-select:all;font-size:.85em">{{ $r['value'] }}</code>
    </div>
@endforeach
