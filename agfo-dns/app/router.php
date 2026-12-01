<?php
// php -S yonlendiricisi: var olan statik dosyalar dogrudan, gerisi Poweradmin index.php
$root = $_SERVER['DOCUMENT_ROOT'];
$path = parse_url($_SERVER['REQUEST_URI'], PHP_URL_PATH);
$file = realpath($root . $path);
if ($path !== '/' && $file !== false && strpos($file, realpath($root)) === 0 && is_file($file)
    && !preg_match('/\.(php|inc|sql|md|lock|json)$/i', $file)) {
    return false;
}
foreach (['config', 'lib', 'vendor', 'sql', 'templates', 'locale', 'data'] as $deny) {
    if (strpos($path, '/' . $deny . '/') === 0) { http_response_code(404); exit; }
}
$_SERVER['SCRIPT_NAME'] = '/index.php';
$_SERVER['SCRIPT_FILENAME'] = $root . '/index.php';
require $root . '/index.php';
