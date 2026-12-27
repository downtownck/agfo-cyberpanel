<?php

namespace App\Support;

/**
 * Hazir ekranlar (AGFO_READY, virgulle adresler). Bos ise her sey aciktir.
 * Doluysa listede olmayan menu satirlari ve sayfa ici baglantilar soluk ve tiklanamaz gorunur.
 */
class Ready
{
    /** @return array<int, string> */
    public static function paths(): array
    {
        return array_values(array_filter(
            array_map('trim', explode(',', (string) config('agfo.ready'))),
            fn (string $p): bool => (bool) preg_match('#^/[a-z0-9/-]+$#', $p),
        ));
    }

    public static function css(): string
    {
        $paths = self::paths();
        if (! $paths) {
            return '';
        }
        $menu = implode('', array_map(fn (string $p): string => ':not([href$="'.$p.'"])', $paths));
        $page = implode('', array_map(fn (string $p): string => ':not([href*="'.$p.'"])', array_diff($paths, ['/admin'])));
        $off = '{opacity:.36;filter:grayscale(1);pointer-events:none}';

        return '<style>.fi-main-sidebar .fi-sidebar-item a'.$menu.$off
            .'.fi-main a[href*="/agfo/"]'.$page.',.fi-main a[href*="/admin/wordpress/"]'.$page.$off.'</style>';
    }
}
