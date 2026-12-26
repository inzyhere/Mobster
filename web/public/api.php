<?php
declare(strict_types=1);
require_once __DIR__ . '/account-session.php';
web_headers();
if (($_SERVER['REQUEST_METHOD']??'') !== 'GET') {
    header('Allow: GET');
    web_json(405, ['code' => 'method_not_allowed']);
}
try {
    [$path,$query,$headers]=mobster_gateway_request($_GET,$_SERVER['HTTP_X_FEED_SESSION']??'');
    $auth=web_auth_headers();
    if($auth&&$path==='/v1/search')$query['personalized']='1';
    [$status,$body]=web_upstream($path,'GET',$query,array_merge($auth,$headers));
    if($status===401&&$auth){web_forget_session();web_json(401,['code'=>'session_expired']);}
    web_json($status,$body);
} catch(InvalidArgumentException $e) {web_json(400,['code'=>'invalid_request']);}
catch(Throwable $e) {web_json(503,['code'=>'api_unavailable']);}
