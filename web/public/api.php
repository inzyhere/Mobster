<?php
declare(strict_types=1);
require __DIR__ . '/gateway.php';
header('Content-Type: application/json; charset=utf-8');
header('Cache-Control: no-store');
header('X-Content-Type-Options: nosniff');
header('Referrer-Policy: no-referrer');
function respond(int $status, array $body): never {
    http_response_code($status);
    echo json_encode($body, JSON_INVALID_UTF8_SUBSTITUTE | JSON_UNESCAPED_SLASHES);
    exit;
}
if ($_SERVER['REQUEST_METHOD'] !== 'GET') {
    header('Allow: GET');
    respond(405, ['code' => 'method_not_allowed']);
}
try {
    [$path, $query, $headers] = mobster_gateway_request($_GET, $_SERVER['HTTP_X_FEED_SESSION'] ?? '');
} catch (InvalidArgumentException $e) {
    respond(400, ['code' => 'invalid_request']);
}
if (!function_exists('curl_init')) {
    respond(503, ['code' => 'api_unavailable']);
}
// Single audited backend origin. Never forward cookies, credentials or caller-supplied URLs.
$url = MOBSTER_API_ORIGIN . $path . ($query ? '?' . http_build_query($query, '', '&', PHP_QUERY_RFC3986) : '');
$raw = '';
$ch = curl_init($url);
curl_setopt_array($ch, [
    CURLOPT_HTTPHEADER => array_merge(['Accept: application/json'], $headers),
    CURLOPT_FOLLOWLOCATION => false,
    CURLOPT_PROTOCOLS => CURLPROTO_HTTPS,
    CURLOPT_CONNECTTIMEOUT => 5,
    CURLOPT_TIMEOUT => 25,
    CURLOPT_SSL_VERIFYPEER => true,
    CURLOPT_SSL_VERIFYHOST => 2,
    CURLOPT_WRITEFUNCTION => static function ($handle, string $chunk) use (&$raw): int {
        if (strlen($raw) + strlen($chunk) > 2 * 1024 * 1024) return 0;
        $raw .= $chunk;
        return strlen($chunk);
    },
]);
$ok = curl_exec($ch);
$status = curl_getinfo($ch, CURLINFO_RESPONSE_CODE);
curl_close($ch);
if (!$ok || !in_array($status, [200, 400, 401, 403, 404, 409, 429, 503], true)) {
    respond(503, ['code' => 'api_unavailable']);
}
$body = json_decode($raw, true);
if (!is_array($body) || array_is_list($body)) respond(503, ['code' => 'invalid_response']);
respond($status, $body);
