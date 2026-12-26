<?php
declare(strict_types=1);

/** Only the two owned document hosts are routed. API / association paths are never redirected. */
function mobster_device_host(array $server): ?string {
    $host = strtolower($server['HTTP_HOST'] ?? '');
    if (!in_array($host, ['mobster.online', 'www.mobster.online', 'm.mobster.online'], true)
        || ($server['REQUEST_METHOD'] ?? 'GET') !== 'GET'
        || parse_url($server['REQUEST_URI'] ?? '/', PHP_URL_PATH) !== '/') {
        return null;
    }
    $ua = $server['HTTP_USER_AGENT'] ?? '';
    $hint = $server['HTTP_SEC_CH_UA_MOBILE'] ?? '';
    // Tablets and desktop mode use the full site. Do not route by screen width.
    $tablet = preg_match('/iPad|Tablet|Android(?!.*Mobile)/i', $ua) === 1;
    $mobile = !$tablet && ($hint === '?1' || ($hint !== '?0'
        && preg_match('/iPhone|iPod|Android.*Mobile|Windows Phone|Mobile Safari/i', $ua) === 1));
    $desired = $mobile ? 'm.mobster.online' : 'mobster.online';
    return $host === $desired ? null : $desired;
}
