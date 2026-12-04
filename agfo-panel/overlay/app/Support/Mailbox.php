<?php

namespace App\Support;

/**
 * Purelymail posta kutusu okuyucu (IMAP, imap.purelymail.com:993 SSL).
 * Kutu sifreleri agfo_settings icinde sifreli tutulur, ekrana geri basilmaz.
 */
class Mailbox
{
    public const BOXES = 'mail.boxes';
    public const HOST = '{imap.purelymail.com:993/imap/ssl}';

    /** @return array<string, string> address => password */
    public static function boxes(): array
    {
        $raw = Settings::getSecret(self::BOXES);
        $data = $raw ? json_decode($raw, true) : [];

        return is_array($data) ? $data : [];
    }

    /** @return array<int, string> */
    public static function addresses(): array
    {
        $list = array_keys(self::boxes());
        sort($list);

        return $list;
    }

    public static function save(string $address, string $password): void
    {
        $boxes = self::boxes();
        $boxes[strtolower(trim($address))] = $password;
        Settings::putSecret(self::BOXES, json_encode($boxes));
    }

    public static function forget(string $address): void
    {
        $boxes = self::boxes();
        unset($boxes[strtolower(trim($address))]);
        Settings::putSecret(self::BOXES, json_encode($boxes));
    }

    /** @return resource|\IMAP\Connection */
    public static function open(string $address, string $folder = 'INBOX', ?string $password = null)
    {
        if (! function_exists('imap_open')) {
            throw new \RuntimeException('Sunucuda PHP IMAP eklentisi yok.');
        }
        $password ??= self::boxes()[strtolower($address)] ?? null;
        if ($password === null) {
            throw new \RuntimeException('Bu kutunun şifresi kayıtlı değil.');
        }
        imap_timeout(IMAP_OPENTIMEOUT, 15);
        imap_timeout(IMAP_READTIMEOUT, 30);
        $conn = @imap_open(self::HOST.$folder, $address, $password, OP_READONLY, 1);
        if (! $conn) {
            $err = imap_last_error() ?: 'bağlantı kurulamadı';
            imap_errors();
            throw new \RuntimeException('Posta kutusuna girilemedi: '.$err);
        }

        return $conn;
    }

    /** Sifreyi dogrular (kaydetmeden once). */
    public static function test(string $address, string $password): void
    {
        imap_close(self::open($address, 'INBOX', $password));
    }

    /** @return array<int, array<string, mixed>> */
    public static function messages(string $address, int $limit = 50): array
    {
        $conn = self::open($address);
        try {
            $total = imap_num_msg($conn);
            if ($total < 1) {
                return [];
            }
            $from = max(1, $total - $limit + 1);
            $rows = imap_fetch_overview($conn, $from.':'.$total, 0) ?: [];
            $out = [];
            foreach (array_reverse($rows) as $r) {
                $out[] = [
                    'uid' => (int) $r->uid,
                    'from' => self::decode($r->from ?? ''),
                    'subject' => self::decode($r->subject ?? '') ?: '(konu yok)',
                    'date' => isset($r->date) ? date('d.m.Y H:i', strtotime($r->date) ?: time()) : '',
                    'seen' => ! empty($r->seen),
                ];
            }

            return $out;
        } finally {
            imap_close($conn);
        }
    }

    /** @return array{subject: string, from: string, to: string, date: string, body: string, html: bool, attachments: array<int, string>} */
    public static function read(string $address, int $uid): array
    {
        $conn = self::open($address);
        try {
            $no = imap_msgno($conn, $uid);
            if (! $no) {
                throw new \RuntimeException('İleti bulunamadı.');
            }
            $h = imap_headerinfo($conn, $no);
            $structure = imap_fetchstructure($conn, $no);
            $parts = ['plain' => '', 'html' => '', 'attachments' => []];
            self::walk($conn, $no, $structure, '', $parts);
            $html = $parts['plain'] === '' && $parts['html'] !== '';

            return [
                'subject' => self::decode($h->subject ?? '') ?: '(konu yok)',
                'from' => self::decode($h->fromaddress ?? ''),
                'to' => self::decode($h->toaddress ?? ''),
                'date' => isset($h->date) ? date('d.m.Y H:i', strtotime($h->date) ?: time()) : '',
                'body' => $html ? self::cleanHtml($parts['html']) : $parts['plain'],
                'html' => $html,
                'attachments' => $parts['attachments'],
            ];
        } finally {
            imap_close($conn);
        }
    }

    private static function walk($conn, int $no, object $part, string $section, array &$out): void
    {
        if (! empty($part->parts)) {
            foreach ($part->parts as $i => $sub) {
                self::walk($conn, $no, $sub, $section === '' ? (string) ($i + 1) : $section.'.'.($i + 1), $out);
            }

            return;
        }
        $params = [];
        foreach (array_merge((array) ($part->parameters ?? []), (array) ($part->dparameters ?? [])) as $p) {
            $params[strtolower($p->attribute)] = $p->value;
        }
        $name = $params['filename'] ?? $params['name'] ?? '';
        if ($name !== '' || (isset($part->disposition) && strtolower($part->disposition) === 'attachment')) {
            $out['attachments'][] = self::decode($name ?: 'ek');

            return;
        }
        if ((int) $part->type !== 0) {
            return;
        }
        $raw = imap_fetchbody($conn, $no, $section === '' ? '1' : $section, FT_PEEK);
        $raw = match ((int) $part->encoding) {
            3 => base64_decode($raw) ?: '',
            4 => quoted_printable_decode($raw),
            default => $raw,
        };
        $charset = strtoupper($params['charset'] ?? 'UTF-8');
        if ($charset !== 'UTF-8' && $charset !== 'US-ASCII') {
            $raw = @mb_convert_encoding($raw, 'UTF-8', $charset) ?: $raw;
        }
        $key = strtolower($part->subtype ?? '') === 'html' ? 'html' : 'plain';
        $out[$key] .= $raw;
    }

    private static function decode(string $value): string
    {
        $value = trim($value);
        if ($value === '') {
            return '';
        }

        return trim((string) @iconv_mime_decode($value, ICONV_MIME_DECODE_CONTINUE_ON_ERROR, 'UTF-8')) ?: $value;
    }

    /** HTML'i guvenli duz metne cevirir (script/stil/uzak icerik yuklenmez). */
    private static function cleanHtml(string $html): string
    {
        $html = preg_replace('#<(script|style|head)[^>]*>.*?</\1>#is', '', $html) ?? '';
        $html = preg_replace('#<br\s*/?>|</p>|</div>|</tr>|</h[1-6]>|</li>#i', "\n", $html) ?? '';
        $text = html_entity_decode(strip_tags($html), ENT_QUOTES | ENT_HTML5, 'UTF-8');
        $text = preg_replace("/[ \t]+/", ' ', $text) ?? '';
        $text = preg_replace("/\n\s*\n\s*\n+/", "\n\n", $text) ?? '';

        return trim($text);
    }
}
