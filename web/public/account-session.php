<?php
declare(strict_types=1);
require_once __DIR__ . '/transport.php';
const WEB_SESSION_COOKIE='__Host-MobsterWeb';
function web_origin_allowed(array $server): bool {
    $host=strtolower($server['HTTP_HOST']??'');
    return in_array($host,['mobster.online','m.mobster.online','www.mobster.online'],true)
        && ($server['HTTP_ORIGIN']??'')==='https://'.$host
        && ($server['HTTP_X_MOBSTER_WEB']??'')==='1';
}
function web_session_configuration_valid(): bool {
    $cookie=session_get_cookie_params();
    return session_name()===WEB_SESSION_COOKIE
        &&($cookie['domain']??null)===''&&($cookie['path']??null)==='/'
        &&($cookie['lifetime']??null)===0&&($cookie['secure']??null)===true
        &&($cookie['httponly']??null)===true&&($cookie['samesite']??null)==='Lax'
        &&session_cache_limiter()==='nocache'
        &&ini_get('session.use_strict_mode')==='1'&&ini_get('session.use_cookies')==='1'
        &&ini_get('session.use_only_cookies')==='1'&&ini_get('session.use_trans_sid')==='0';
}
function web_open_session(bool $create=false): bool {
    if(session_status()===PHP_SESSION_ACTIVE){
        if(!web_session_configuration_valid())throw new RuntimeException('session unavailable');
        return true;
    }
    if(!$create&&!isset($_COOKIE[WEB_SESSION_COOKIE]))return false;
    // Shared hosting may inherit its own session cookie domain/settings.
    // __Host- cookies must be Secure, Path=/ and have no Domain attribute.
    foreach(['session.use_strict_mode'=>'1','session.use_cookies'=>'1',
             'session.use_only_cookies'=>'1','session.use_trans_sid'=>'0'] as $key=>$value){
        ini_set($key,$value);
        if(ini_get($key)!==$value)throw new RuntimeException('session unavailable');
    }
    if(session_name(WEB_SESSION_COOKIE)===false
        ||!session_set_cookie_params(['lifetime'=>0,'path'=>'/','domain'=>'',
                                      'secure'=>true,'httponly'=>true,'samesite'=>'Lax'])
        ||session_cache_limiter('nocache')===false)throw new RuntimeException('session unavailable');
    if(!web_session_configuration_valid())throw new RuntimeException('session unavailable');
    if(!session_start())throw new RuntimeException('session unavailable');
    return true;
}
function web_forget_session(): void {
    if(session_status()===PHP_SESSION_ACTIVE){
        $_SESSION=[];
        session_destroy();
    }
    setcookie(WEB_SESSION_COOKIE,'',['expires'=>time()-3600,'path'=>'/','domain'=>'','secure'=>true,'httponly'=>true,'samesite'=>'Lax']);
}
function web_session_valid(array $result, ?string $owner=null): bool {
    $id=$result['accountId']??null;
    if(!is_string($id)||!preg_match('/^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/iD',$id)||($owner!==null&&!hash_equals($owner,$id)))return false;
    foreach(['accessToken','refreshToken'] as $k)if(!is_string($result[$k]??null)||!preg_match('/^[A-Za-z0-9_-]{32,2048}$/D',$result[$k]))return false;
    foreach(['expiresAt','refreshExpiresAt'] as $k)if(!is_string($result[$k]??null)||strtotime($result[$k])===false||strtotime($result[$k])<=time())return false;
    return true;
}
function web_saved_session(array $data): array {
    return array_intersect_key($data,array_flip(['accountId','accessToken','expiresAt','refreshToken','refreshExpiresAt']));
}
/** Session lock serializes refresh rotation and avoids replay of stale refresh tokens. */
function web_auth_headers(bool $required=false): array {
    $expect=$_SERVER['HTTP_X_MOBSTER_ACCOUNT']??'';
    if($expect===''){if($required)web_json(401,['code'=>'sign_in_required']);return [];}
    if(!web_open_session()||!isset($_SESSION['account'])){
        web_json(401,['code'=>'sign_in_required']);
    }
    $saved=$_SESSION['account'];
    if(!is_array($saved)||!is_string($saved['accountId']??null)||!hash_equals($saved['accountId'],$expect))web_json(409,['code'=>'account_changed']);
    if(!is_array($saved)||!isset($saved['accountId'],$saved['refreshToken'],$saved['refreshExpiresAt'],$saved['expiresAt'],$saved['accessToken'])
        ||strtotime($saved['refreshExpiresAt'])<=time()){
        web_forget_session();web_json(401,['code'=>'session_expired']);
    }
    if(strtotime($saved['expiresAt'])<=time()+45){
        [$status,$data]=web_upstream('/v1/auth/refresh','POST',[],[],['refreshToken'=>$saved['refreshToken']]);
        if($status!==200){
            // A lost rotation response must not cause replays: fail closed if the outcome is uncertain.
            web_forget_session();web_json($status===503?503:401,['code'=>$status===503?'session_refresh_unavailable':'session_expired']);
        }
        if(!web_session_valid($data,$saved['accountId'])){web_forget_session();web_json(401,['code'=>'session_expired']);}
        $_SESSION['account']=$saved=web_saved_session($data);
    }
    return ['Authorization: Bearer '.$saved['accessToken']];
}
