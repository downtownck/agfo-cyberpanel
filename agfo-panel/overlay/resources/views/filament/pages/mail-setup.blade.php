@forelse ($rows as [$k, $v])
    <div style="padding:.6rem 0;border-bottom:1px solid rgb(127 127 127 / .2);overflow-wrap:anywhere">
        <div style="opacity:.7;font-size:.85em">{{ $k }}</div>
        <code style="user-select:all">{{ $v }}</code>
    </div>
@empty
    <p style="margin:0">Outlook ve telefon bağlantısı kapalı. Bu adres yalnız Webmail ile açılır.</p>
@endforelse
