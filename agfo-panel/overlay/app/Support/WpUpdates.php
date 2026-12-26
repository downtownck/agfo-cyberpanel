<?php

namespace App\Support;

/** Motorun listesinden eklenti ya da temalar; bekleyen guncellemeler ogenin icine yazilir. */
class WpUpdates
{
    public const STATUS = [
        'ready' => ['Güncelleme var', 'warning'],
        'trial' => ['Denemede', 'info'],
        'clash' => ['İçerik farklı', 'danger'],
        'blocked' => ['Site eski', 'gray'],
        'idle' => ['Kapalı, eski', 'gray'],
        'archived' => ['Arşivde', 'gray'],
        'ok' => ['Güncel', 'success'],
    ];

    /** @return array<string, array<string, mixed>> klasor adi => oge + updates[] */
    public static function items(string $kind): array
    {
        $data = WpEngine::overview();
        $items = $covered = [];
        foreach ($data[$kind.'s'] ?? [] as $p) {
            $items[$p['slug']] = $p + ['updates' => []];
        }
        foreach ($data['upstream'] ?? [] as $u) {
            if ($u['kind'] !== $kind) {
                continue;
            }
            foreach (collect($u['targets'])->concat($u['blocked'])->pluck('folder')->unique() as $folder) {
                if (! isset($items[$folder])) {
                    continue;
                }
                $targets = collect($u['targets'])->where('folder', $folder)->values()->all();
                $blocked = collect($u['blocked'])->where('folder', $folder)->values()->all();
                foreach ([...$targets, ...$blocked] as $t) {
                    $covered[$folder][$t['site']] = true;
                }
                $items[$folder]['updates'][] = ['slug' => $u['slug'], 'name' => $u['name'], 'newest' => $u['newest'], 'newest_version' => $u['newest_version'],
                    'targets' => $targets, 'blocked' => $blocked, 'state' => $targets ? 'ready' : 'blocked'];
            }
        }
        foreach ($items as $slug => $p) {
            $sites = collect($p['sites'])->whereIn('site', $p['behind'])->reject(fn (array $s): bool => isset($covered[$slug][$s['site']]))->values()->all();
            if ($sites) {
                $items[$slug]['updates'][] = ['slug' => $slug, 'name' => $p['name'], 'newest' => $p['newest'], 'newest_version' => $p['newest_version'],
                    'targets' => $sites, 'blocked' => [], 'state' => $p['clash'] || ! $p['newest'] ? 'clash' : (! empty($p['trial']) ? 'trial' : 'ready')];
            }
        }
        uasort($items, fn (array $a, array $b): int => mb_strtolower($a['name']) <=> mb_strtolower($b['name']));

        return $items;
    }

    /** Geride kalan siteler. @return array<int, array<string, mixed>> */
    public static function sites(array $item, bool $activeOnly): array
    {
        $all = [];
        foreach ($item['updates'] as $u) {
            array_push($all, ...$u['targets'], ...$u['blocked']);
        }

        return array_values(array_filter($all, fn (array $s): bool => ! $activeOnly || ! empty($s['active'])));
    }

    public static function status(array $item): string
    {
        $active = [];
        foreach ($item['updates'] as $u) {
            foreach ($u['targets'] as $s) {
                $active[$u['state']] = ($active[$u['state']] ?? false) || ! empty($s['active']);
            }
        }

        return match (true) {
            ! empty($active['ready']) => 'ready',
            ! empty($active['trial']) => 'trial',
            $item['clash'] || isset($active['clash']) => 'clash',
            (bool) $active => 'idle',
            $item['updates'] !== [] => 'blocked',
            (bool) $item['archived'] => 'archived',
            default => 'ok',
        };
    }

    /** Tek tusla guncellenebilecekler: yalniz etkin olduklari siteler. @return array<string, array<string, mixed>> */
    public static function ready(string $kind): array
    {
        $out = [];
        foreach (self::items($kind) as $slug => $item) {
            foreach ($item['updates'] as $i => $u) {
                $u['targets'] = array_values(array_filter($u['targets'], fn (array $s): bool => ! empty($s['active'])));
                if ($u['state'] === 'ready' && $u['targets']) {
                    $out[$slug.':'.$i] = $u;
                }
            }
        }

        return $out;
    }
}
