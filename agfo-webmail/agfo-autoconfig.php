<?php
/**
 * Mail client settings for every domain served here.
 * autodiscover.<domain> (Outlook) and autoconfig.<domain> (Thunderbird and others).
 * Hands out server names only; never asks for or sees a password.
 */
$cfg = json_decode((string) @file_get_contents(dirname(__DIR__) . '/agfo-autoconfig.json'), true);
$mail = (string) ($cfg['mail_host'] ?? '');
$host = strtolower(preg_replace('/:\d+$/', '', (string) ($_SERVER['HTTP_HOST'] ?? '')));
if ($mail === '' || !preg_match('/^(autodiscover|autoconfig)\.((?:[a-z0-9-]+\.)+[a-z]{2,63})$/', $host, $m)) {
    http_response_code(404);
    exit;
}
[, $kind, $domain] = $m;
if (in_array($domain, (array) ($cfg['own'] ?? []), true)) {
    $mail = 'mail.' . $domain; // own name with its own certificate
}
$path = strtolower((string) parse_url((string) $_SERVER['REQUEST_URI'], PHP_URL_PATH));
$x = fn(string $v): string => htmlspecialchars($v, ENT_XML1 | ENT_QUOTES, 'UTF-8');
header('Cache-Control: no-store');
header('X-Content-Type-Options: nosniff');

if ($kind === 'autodiscover' && str_ends_with($path, '/autodiscover.json')) {
    header('Content-Type: application/json; charset=utf-8');
    echo json_encode(['Protocol' => 'AutodiscoverV1', 'Url' => "https://$host/autodiscover/autodiscover.xml"], JSON_UNESCAPED_SLASHES);
    exit;
}
if ($kind === 'autodiscover' && str_ends_with($path, '/autodiscover.xml')) {
    $body = (string) file_get_contents('php://input', false, null, 0, 16384);
    $email = preg_match('~<(?:\w+:)?EMailAddress>\s*([^<>\s]{3,254})\s*</~i', $body, $e) ? $e[1] : '';
    if (!filter_var($email, FILTER_VALIDATE_EMAIL)) {
        $email = '';
    }
    $login = $email === '' ? '' : '<LoginName>' . $x($email) . '</LoginName>';
    $p = fn(string $type, int $port, string $enc): string => "<Protocol><Type>$type</Type><Server>" . $x($mail) . "</Server><Port>$port</Port>$login"
        . "<DomainRequired>off</DomainRequired><SPA>off</SPA><Encryption>$enc</Encryption><SSL>" . ($enc === 'SSL' ? 'on' : 'off') . '</SSL><AuthRequired>on</AuthRequired></Protocol>';
    header('Content-Type: application/xml; charset=utf-8');
    echo '<?xml version="1.0" encoding="utf-8"?>'
        . '<Autodiscover xmlns="http://schemas.microsoft.com/exchange/autodiscover/responseschema/2006">'
        . '<Response xmlns="http://schemas.microsoft.com/exchange/autodiscover/outlook/responseschema/2006a">'
        . ($email === '' ? '' : '<User><DisplayName>' . $x($email) . '</DisplayName></User>')
        . '<Account><AccountType>email</AccountType><Action>settings</Action>'
        . $p('IMAP', 993, 'SSL') . $p('SMTP', 587, 'TLS')
        . '</Account></Response></Autodiscover>';
    exit;
}
if (str_ends_with($path, '/mail/config-v1.1.xml')) {
    $s = fn(string $tag, string $type, int $port, string $sock): string => "<$tag type=\"$type\"><hostname>" . $x($mail) . "</hostname><port>$port</port>"
        . "<socketType>$sock</socketType><username>%EMAILADDRESS%</username><authentication>password-cleartext</authentication></$tag>";
    header('Content-Type: application/xml; charset=utf-8');
    echo '<?xml version="1.0" encoding="utf-8"?><clientConfig version="1.1"><emailProvider id="' . $x($domain) . '">'
        . '<domain>' . $x($domain) . '</domain><displayName>' . $x($domain) . '</displayName><displayShortName>' . $x($domain) . '</displayShortName>'
        . $s('incomingServer', 'imap', 993, 'SSL') . $s('outgoingServer', 'smtp', 587, 'STARTTLS')
        . '<webMail><loginPage url="https://webmail.' . $x($domain) . '/"/></webMail></emailProvider></clientConfig>';
    exit;
}
http_response_code(404);
