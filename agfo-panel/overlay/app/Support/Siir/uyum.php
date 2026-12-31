<?php

/**
 * Siir motorunun kullandigi az sayidaki WordPress islevinin panel karsiligi.
 * Yalniz SiirMotor yukler; veritabani panelin kendi baglantisidir.
 */

use Illuminate\Support\Facades\Cache;
use Illuminate\Support\Facades\DB;

defined('ABSPATH') || define('ABSPATH', __DIR__.'/');
defined('AGFO_PTR_VERSION') || define('AGFO_PTR_VERSION', '5.5.0');
defined('ARRAY_A') || define('ARRAY_A', 'ARRAY_A');
defined('MINUTE_IN_SECONDS') || define('MINUTE_IN_SECONDS', 60);
defined('HOUR_IN_SECONDS') || define('HOUR_IN_SECONDS', 3600);
defined('DAY_IN_SECONDS') || define('DAY_IN_SECONDS', 86400);

class WP_Error
{
    public function __construct(private string $code = '', private string $message = '', private mixed $data = null) {}

    public function get_error_code(): string
    {
        return $this->code;
    }

    public function get_error_message(): string
    {
        return $this->message;
    }

    public function get_error_data(): mixed
    {
        return $this->data;
    }
}

class AGFO_PTR_Native_Tracker
{
    public static function boot(...$a): void {}
}

/** Motorun kullandigi $wpdb yontemleri. */
class SiirDb
{
    public string $prefix = 'wp_';

    public int $insert_id = 0;

    public function esc_like(string $v): string
    {
        return addcslashes($v, '_%\\');
    }

    public function prepare(string $sql, ...$args): string
    {
        $args = count($args) === 1 && is_array($args[0]) ? array_values($args[0]) : $args;
        $i = 0;

        return (string) preg_replace_callback('/%([dsf%])/', function (array $m) use ($args, &$i): string {
            if ($m[1] === '%') {
                return '%';
            }
            $v = $args[$i++] ?? '';

            return match ($m[1]) {
                'd' => (string) (int) $v,
                'f' => (string) (float) $v,
                default => DB::getPdo()->quote((string) $v),
            };
        }, $sql);
    }

    public function get_results(string $sql, $as = null): array
    {
        return array_map(fn ($r): array => (array) $r, DB::select($sql));
    }

    public function get_row(string $sql, $as = null): ?array
    {
        return $this->get_results($sql)[0] ?? null;
    }

    public function get_var(string $sql): ?string
    {
        $row = $this->get_row($sql);
        $v = $row ? reset($row) : null;

        return $v === null ? null : (string) $v;
    }

    public function insert(string $table, array $data, $format = null): int
    {
        $this->insert_id = (int) DB::table($table)->insertGetId($data);

        return 1;
    }

    public function update(string $table, array $data, array $where, $f = null, $wf = null): int
    {
        return DB::table($table)->where($where)->update($data);
    }

    public function delete(string $table, array $where, $f = null): int
    {
        return $where ? DB::table($table)->where($where)->delete() : 0;
    }

    public function get_charset_collate(): string
    {
        return '';
    }
}

$GLOBALS['wpdb'] = new SiirDb;

/* Kancalar: panelde yok. */
function add_action(...$a) { return true; }
function add_filter(...$a) { return true; }
function register_activation_hook(...$a) {}
function apply_filters($tag, $value, ...$a) { return $value; }

/* Yetki: panele giris yapmis yonetici adina calisir. */
function check_ajax_referer(...$a) { return 1; }
function current_user_can(...$a) { return true; }
function get_current_user_id() { return 1; }

function wp_send_json_success($data = null, $status = 200) { throw new \App\Support\Siir\SiirYanit(true, (array) $data); }
function wp_send_json_error($data = null, $status = 400) { throw new \App\Support\Siir\SiirYanit(false, (array) $data); }

function is_wp_error($v) { return $v instanceof WP_Error; }
function absint($v) { return abs((int) $v); }
function wp_unslash($v) { return $v; }
function wp_json_encode($v, $flags = 0, $depth = 512) { return json_encode($v, $flags | JSON_INVALID_UTF8_SUBSTITUTE, $depth); }
function wp_check_invalid_utf8($v, $strip = false) { return mb_check_encoding((string) $v, 'UTF-8') ? (string) $v : mb_scrub((string) $v, 'UTF-8'); }
function sanitize_key($v) { return (string) preg_replace('/[^a-z0-9_\-]/', '', strtolower(is_scalar($v) ? (string) $v : '')); }
function sanitize_text_field($v)
{
    $v = is_scalar($v) ? wp_check_invalid_utf8((string) $v) : '';
    $v = str_contains($v, '<') ? strip_tags((string) preg_replace('/<(?![a-z\/!?])/i', '&lt;', $v)) : $v;

    return trim((string) preg_replace('/[\r\n\t ]+/', ' ', $v));
}
function sanitize_textarea_field($v) { return implode("\n", array_map('sanitize_text_field', preg_split('/\r\n|\r|\n/', is_scalar($v) ? (string) $v : ''))); }
function esc_html($v) { return htmlspecialchars((string) $v, ENT_QUOTES, 'UTF-8'); }
function esc_attr($v) { return esc_html($v); }
function number_format_i18n($v, $d = 0) { return number_format((float) $v, (int) $d, ',', '.'); }

function current_time($type, $gmt = 0)
{
    $t = now($gmt ? 'UTC' : 'Europe/Istanbul');

    return $type === 'mysql' ? $t->format('Y-m-d H:i:s') : ($type === 'timestamp' ? $t->getTimestamp() : $t->format((string) $type));
}
function wp_salt($s = 'auth') { return hash('sha256', $s.'|'.config('app.key')); }
function wp_generate_uuid4() { return (string) \Illuminate\Support\Str::uuid(); }

/* Ayar yok: motor kendi varsayilanlarini kullanir. */
function get_option($k, $d = false) { return $d; }
function update_option(...$a) { return true; }
function add_option(...$a) { return true; }
function delete_option(...$a) { return true; }

function get_transient($k) { return Cache::get('siir:'.$k, false); }
function set_transient($k, $v, $ttl = 0) { return Cache::put('siir:'.$k, $v, $ttl ?: null); }
function delete_transient($k) { return Cache::forget('siir:'.$k); }
