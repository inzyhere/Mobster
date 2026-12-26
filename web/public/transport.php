<?php
declare(strict_types=1);
require_once __DIR__ . '/gateway.php';

function web_json(int $status, array $body): never {
    http_response_code($status);
    echo json_encode($body, JSON_INVALID_UTF8_SUBSTITUTE | JSON_UNESCAPED_SLASHES);
    exit;
}
function web_headers(): void {
    header('Content-Type: application/json; charset=utf-8');
    header('Cache-Control: private, no-store');
    header('X-Content-Type-Options: nosniff');
    header('Referrer-Policy: no-referrer');
}
/** Fixed upstream, bounded responses, no redirects, no caller-selected URLs. */
function web_upstream(string $path, string $method='GET', array $query=[], array $headers=[], ?array $body=null): array {
    if (!function_exists('curl_init') || (!str_starts_with($path, '/v1/') && $path!=='/.well-known/webauthn') || str_contains($path, '..')) return [503,['code'=>'api_unavailable']];
    $url=MOBSTER_API_ORIGIN.$path.($query?'?'.http_build_query($query,'','&',PHP_QUERY_RFC3986):'');
    $raw='';
    $ch=curl_init($url);
    $options=[
        CURLOPT_HTTPHEADER=>array_merge(['Accept: application/json'], $headers, $body!==null?['Content-Type: application/json']:[]),
        CURLOPT_CUSTOMREQUEST=>$method, CURLOPT_FOLLOWLOCATION=>false,
        CURLOPT_PROTOCOLS=>CURLPROTO_HTTPS, CURLOPT_CONNECTTIMEOUT=>5, CURLOPT_TIMEOUT=>25,
        CURLOPT_SSL_VERIFYPEER=>true, CURLOPT_SSL_VERIFYHOST=>2,
        CURLOPT_WRITEFUNCTION=>static function($handle,string $chunk)use(&$raw):int{
            if(strlen($raw)+strlen($chunk)>2*1024*1024)return 0;
            $raw.=$chunk;return strlen($chunk);
        },
    ];
    if($body!==null)$options[CURLOPT_POSTFIELDS]=json_encode((object)$body,JSON_THROW_ON_ERROR|JSON_UNESCAPED_SLASHES);
    curl_setopt_array($ch,$options);
    $ok=curl_exec($ch);$status=curl_getinfo($ch,CURLINFO_RESPONSE_CODE);curl_close($ch);
    $payload=json_decode($raw,true);
    if(!$ok||!in_array($status,[200,201,202,400,401,403,404,409,422,429,503],true)||!is_array($payload)||array_is_list($payload))return [503,['code'=>'api_unavailable']];
    return [$status,$payload];
}
function web_error_code(array $body): string {
    $code=$body['code']??$body['error']['code']??'request_failed';
    return is_string($code)&&preg_match('/^[a-z0-9_]{1,80}$/D',$code)?$code:'request_failed';
}
function web_body(): array {
    $type=strtolower(explode(';',$_SERVER['CONTENT_TYPE']??'')[0]);
    if($type!=='application/json')throw new InvalidArgumentException();
    $raw=file_get_contents('php://input',false,null,0,32769);
    if(!is_string($raw)||strlen($raw)>32768||!str_starts_with(ltrim($raw),'{'))throw new InvalidArgumentException();
    $decoded=json_decode($raw,true,32,JSON_THROW_ON_ERROR);
    if(!is_array($decoded))throw new InvalidArgumentException();
    return $decoded;
}
