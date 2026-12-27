<?php
// CLI only: print a one-time SnappyMail SSO hash (valid 10 s) for an existing mailbox. Run as the site user.
// With --dis: a Purelymail mailbox; {"password": "...", "domain": bool} comes on stdin (domain: its mail lives there).
if (PHP_SAPI !== 'cli') { exit(1); }
$dis = ($argv[2] ?? '') === '--dis';
$email = strtolower(trim($argv[1] ?? ''));
if (!filter_var($email, FILTER_VALIDATE_EMAIL) || str_contains($email, '*')) { fwrite(STDERR, "invalid address\n"); exit(2); }
$_ENV['SNAPPYMAIL_INCLUDE_AS_API'] = true;
require __DIR__ . '/public_html/index.php';
if ($dis) {
    $in = json_decode((string) stream_get_contents(STDIN), true);
    $password = is_array($in) ? (string) ($in['password'] ?? '') : '';
    if ($password === '') { fwrite(STDERR, "no password\n"); exit(4); }
    $file = APP_DATA_FOLDER_PATH . 'agfo-dis.json';
    $lock = fopen($file . '.lock', 'c');
    flock($lock, LOCK_EX);
    $list = json_decode((string) @file_get_contents($file), true) ?: [];
    $domain = substr((string) strrchr($email, '@'), 1);
    $list['domains'] = array_values(array_diff((array) ($list['domains'] ?? []), [$domain]));
    if (!empty($in['domain'])) { $list['domains'][] = $domain; }
    $list['emails'][$email] = hash('sha256', $email . "\n" . $password);
    file_put_contents($file . '.tmp', json_encode($list));
    chmod($file . '.tmp', 0600);
    rename($file . '.tmp', $file);
    flock($lock, LOCK_UN);
    $hash = \RainLoop\Api::CreateUserSsoHash($email, $password);
    if (!$hash) { fwrite(STDERR, "hash failed\n"); exit(3); }
    echo $hash;
    exit;
}
$cfg = json_decode((string) file_get_contents(APP_DATA_FOLDER_PATH . 'agfo-sso.json'), true);
$hash = \RainLoop\Api::CreateUserSsoHash($email, (string) ($cfg['master_password'] ?? ''));
if (!$hash) { fwrite(STDERR, "hash failed\n"); exit(3); }
echo $hash;
