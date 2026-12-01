<?php
// php -S yonlendiricisi: DomainMOD klasik cok dosyali PHP; ic klasorler disariya kapali
$root = realpath($_SERVER['DOCUMENT_ROOT']);
$path = parse_url($_SERVER['REQUEST_URI'], PHP_URL_PATH);
foreach (['/_includes', '/classes', '/vendor', '/temp', '/docs', '/.git'] as $deny) {
    if ($path === $deny || strpos($path, $deny . '/') === 0) { http_response_code(404); exit; }
}
if (preg_match('/\.(md|lock|sql|log|inc\.php)$/i', $path)) { http_response_code(404); exit; }
return false;
