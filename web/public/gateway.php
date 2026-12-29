<?php
declare(strict_types=1);
const MOBSTER_API_ORIGIN = 'https://mobster-platform-api-3kk4.onrender.com';

function mobster_gateway_request(array $args, string $session): array {
    if (count($args) > 7) throw new InvalidArgumentException();
    foreach ($args as $v) if (!is_string($v) || strlen($v) > 4096 || preg_match('/[\x00-\x1f\x7f]/', $v)) throw new InvalidArgumentException();
    $operation = $args['operation'] ?? '';
    $get = static function (string $key, string $default = '') use ($args): string {
        return $args[$key] ?? $default;
    };
    $allowed = static function (array $keys) use ($args): void {
        if (array_diff(array_keys($args), array_merge(['operation'], $keys))) throw new InvalidArgumentException();
    };
    $headers = [];
    if ($session !== '') {
        if (strlen($session) > 4096 || !preg_match('/^[A-Za-z0-9._~+\/=\-]+$/D', $session)) throw new InvalidArgumentException();
        $headers[] = 'X-Feed-Session: ' . $session;
    }
    if ($operation === 'feed') {
        $allowed(['surface', 'cursor', 'q']);
        $surface = $get('surface', 'home');
        if (!in_array($surface, ['home', 'shorts', 'music'], true)) throw new InvalidArgumentException();
        $q = ['surface' => $surface, 'limit' => '18'];
        if ($get('cursor') !== '') {
            if ($session === '') throw new InvalidArgumentException();
            $q['cursor'] = $get('cursor');
        }
        if ($get('q') !== '') {
            if ($surface !== 'music' || strlen($get('q')) > 400) throw new InvalidArgumentException();
            $q['q'] = $get('q');
        }
        return ['/v1/feed', $q, $headers];
    }
    if ($operation === 'search') {
        $allowed(['q', 'page', 'cursor', 'refresh']);
        $query = trim($get('q'));
        if ($query === '' || strlen($query) > 2048) throw new InvalidArgumentException();
        $page = $get('page', '0');
        if (!preg_match('/^(0|[1-9][0-9]?|100)$/D', $page)) throw new InvalidArgumentException();
        $refresh = $get('refresh', '0');
        if (!in_array($refresh, ['0', '1'], true) || ($refresh === '1' && $page !== '0')) throw new InvalidArgumentException();
        $q = ['q' => $query, 'kind' => $refresh === '1' ? 'refresh' : 'video', 'page' => $page, 'limit' => '18'];
        if ($get('cursor') !== '') {
            if ($page === '0') throw new InvalidArgumentException();
            $q['cursor'] = $get('cursor');
        }
        return ['/v1/search', $q, []];
    }
    if ($operation === 'music-playback') {
        $allowed(['id']);
        $id = $get('id');
        if ($session === '' || !preg_match('/^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/iD', $id)) throw new InvalidArgumentException();
        return ['/v1/feed/music/' . $id . '/playback', [], $headers];
    }
    throw new InvalidArgumentException();
}

/** The guest search host's local-only suggestion operation.
 * Not admitted by mobster_gateway_request(), so the authenticated public
 * API proxy cannot attach session/account/personalization headers to it.
 */
function mobster_guest_suggest_request(array $args): array {
    if (array_diff(array_keys($args), ['kind', 'q']) ||
        ($args['kind'] ?? null) !== 'suggest' || !is_string($args['q'] ?? null)) {
        throw new InvalidArgumentException();
    }
    $q = trim($args['q']);
    if (strlen($q) > 2048 || preg_match('/[\x00-\x1f\x7f]/', $args['q']) ||
        !preg_match('/^.{2,}$/usD', $q)) throw new InvalidArgumentException();
    return ['/v1/search', ['q'=>$q, 'kind'=>'suggest', 'page'=>'0', 'limit'=>'6']];
}

/** Return bounded text only: no IDs, URLs, metadata or account data. */
function mobster_guest_suggest_titles(array $body): array {
    if (!is_array($body['results'] ?? null)) throw new InvalidArgumentException();
    $titles = [];
    $seen = [];
    foreach (array_slice($body['results'], 0, 6) as $row) {
        if (!is_array($row) || !is_string($row['title'] ?? null)) continue;
        $title = trim($row['title']);
        if ($title === '' || strlen($title) > 512 ||
            preg_match('/[\x00-\x1f\x7f]/', $row['title']) || !preg_match('//u', $title)) continue;
        $key = strtolower($title);
        if (isset($seen[$key])) continue;
        $seen[$key] = true;
        $titles[] = $title;
    }
    return $titles;
}
