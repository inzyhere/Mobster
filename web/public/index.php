<?php
declare(strict_types=1);
require __DIR__ . '/routing.php';
$target = mobster_device_host($_SERVER);
if ($target !== null) {
    header('Cache-Control: private, no-store');
    header('Vary: User-Agent, Sec-CH-UA-Mobile');
    header('Location: https://' . $target . '/', true, 302);
    exit;
}
header('Content-Type: text/html; charset=utf-8');
header('Cache-Control: no-cache');
header('Referrer-Policy: no-referrer');
header('X-Content-Type-Options: nosniff');
header("Content-Security-Policy: default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self' https:; media-src 'self' https:; frame-ancestors 'none'; base-uri 'none'; form-action 'self'; object-src 'none'");
readfile(__DIR__ . '/assets/v2/shell.html');
