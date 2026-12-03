<?php
// CLI only: print a one-time SnappyMail SSO hash (valid 10 s) for an existing mailbox. Run as the site user.
if (PHP_SAPI !== 'cli') { exit(1); }
$email = strtolower(trim($argv[1] ?? ''));
if (!filter_var($email, FILTER_VALIDATE_EMAIL) || str_contains($email, '*')) { fwrite(STDERR, "invalid address\n"); exit(2); }
$_ENV['SNAPPYMAIL_INCLUDE_AS_API'] = true;
require __DIR__ . '/public_html/index.php';
$cfg = json_decode((string) file_get_contents(APP_DATA_FOLDER_PATH . 'agfo-sso.json'), true);
$hash = \RainLoop\Api::CreateUserSsoHash($email, (string) ($cfg['master_password'] ?? ''));
if (!$hash) { fwrite(STDERR, "hash failed\n"); exit(3); }
echo $hash;
