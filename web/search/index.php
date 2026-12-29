<?php
declare(strict_types=1);
if (strtolower($_SERVER['HTTP_HOST'] ?? '') !== 'search.mobster.online') {
    http_response_code(404);
    exit;
}
header('Cache-Control: private, no-store');
header('X-Content-Type-Options: nosniff');
header('Referrer-Policy: no-referrer');
header("Content-Security-Policy: default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self' https:; frame-ancestors 'none'; base-uri 'none'; form-action 'none'");
$method = $_SERVER['REQUEST_METHOD'] ?? '';
if ($method === 'POST') {
    // Shared gateway has a fixed API origin. Never forward cookies, account
    // tokens, caller headers or a caller-selected operation.
    require_once dirname(__DIR__) . '/transport.php';
    web_headers();
    if (($_SERVER['HTTP_ORIGIN'] ?? '') !== 'https://search.mobster.online') {
        web_json(403, ['code' => 'invalid_origin']);
    }
    try {
        $request = web_body();
        if (array_key_exists('kind', $request)) {
            [$path, $params] = mobster_guest_suggest_request($request);
            [$status, $body] = web_upstream($path, 'GET', $params);
            if ($status !== 200) web_json($status, ['code' => 'suggestions_unavailable']);
            if (!is_array($body['results'] ?? null)) web_json(503, ['code' => 'suggestions_unavailable']);
            web_json(200, ['suggestions' => mobster_guest_suggest_titles($body)]);
        }
        if (array_diff(array_keys($request), ['q', 'page', 'cursor', 'refresh'])) {
            throw new InvalidArgumentException();
        }
        [$path, $params] = mobster_gateway_request(['operation' => 'search'] + $request, '');
        [$status, $body] = web_upstream($path, 'GET', $params);
        if ($status !== 200) web_json($status, ['code' => 'search_unavailable']);
        if (!is_array($body['results'] ?? null)) web_json(503, ['code' => 'search_unavailable']);
        web_json(200, array_intersect_key($body, array_flip(
            ['results','next_cursor','has_more','discovery','recheck_after_seconds','partial']
        )));
    } catch (InvalidArgumentException | JsonException $e) {
        web_json(400, ['code' => 'invalid_request']);
    } catch (Throwable $e) {
        web_json(503, ['code' => 'search_unavailable']);
    }
}
if (!in_array($method, ['GET', 'HEAD'], true)) {
    header('Allow: GET, HEAD, POST');
    http_response_code(405);
    exit;
}
header('Content-Type: text/html; charset=utf-8');
?>
<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="color-scheme" content="light dark">
<title>Mobster Video Search</title>
<link rel="icon" href="/logo.svg" type="image/svg+xml">
<link rel="stylesheet" href="/search.css?v=c404a7ad">
<script type="module" src="/search.js?v=5154c7d6"></script>
</head>
<body>
<header>
  <a href="https://mobster.online/" class="brand"><img src="/logo.svg" width="34" height="34" alt="">Mobster</a>
  <span class="beta">Beta</span>
  <button id="theme" aria-label="Dark mode" aria-pressed="false">
    <svg viewBox="0 0 24 24" aria-hidden="true"><path id="moon" d="M20.7 14.1A9 9 0 0 1 9.9 3.3a9 9 0 1 0 10.8 10.8Z"/>
    <g id="sun"><circle cx="12" cy="12" r="4"/><path d="M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.4 1.4m11.2 11.2L19 19M5 19l1.4-1.4M17.6 6.4 19 5"/></g></svg>
  </button>
</header>
<main>
  <section class="intro">
    <svg class="mark" viewBox="0 0 122 88" aria-hidden="true">
      <defs><linearGradient id="ruby" x2="0.3" y2="1"><stop stop-color="#ff5968"/><stop offset="1" stop-color="#ed1532"/></linearGradient></defs>
      <rect x="10" y="19" width="76" height="51" rx="12" fill="#ff6479" opacity=".26" transform="rotate(-14 48 44)"/>
      <rect x="36" y="19" width="76" height="51" rx="12" fill="#ff435b" opacity=".5" transform="rotate(14 74 44)"/>
      <rect x="22" y="21" width="78" height="54" rx="13" fill="url(#ruby)"/>
      <path fill="white" d="M54 35q-3-2-3 2v22q0 4 3 2l20-11q3-2 0-4Z"/>
    </svg>
    <h1>Video search</h1>
    <form role="search" id="form">
      <input id="query" role="combobox" aria-label="Search videos" aria-describedby="notice" aria-autocomplete="list" aria-expanded="false" aria-controls="suggestions" type="search" enterkeyhint="search" maxlength="512" required placeholder="Search videos" dir="auto" autocomplete="off">
      <button id="go" aria-label="Search" type="submit"><svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="10.5" cy="10.5" r="7"/><path d="m16 16 5 5"/></svg></button>
      <ul id="suggestions" role="listbox" aria-label="Search suggestions" hidden></ul>
    </form>
    <p id="notice">Suggestions come from Mobster’s local index. Submitted search terms may go to public search sources: SearXNG (Dailymotion and Sepia Search), Firecrawl, FreeSerp, Internet Archive, Wikimedia Commons, and Tavily when available. Leave out personal details.</p>
    <noscript>Enable JavaScript to search for videos.</noscript>
  </section>
  <section id="matches" hidden aria-label="Search results">
    <div class="bar"><p id="status" role="status" aria-live="polite"></p><button id="refresh" hidden>Refresh</button></div>
    <div id="results"></div>
    <button id="more" hidden>More videos</button>
  </section>
</main>
<footer>Beta coverage is limited. Videos open on the publisher’s site.
  <a href="https://github.com/searxng/searxng/tree/34c191342322802232b0769e07c3bf5c48e22a93"><u>SearXNG</u></a>
  · <a href="/searxng-videos.txt"><u>Adapter source</u></a> (AGPLv3+)</footer>
</body>
</html>
