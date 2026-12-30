<?php
declare(strict_types=1);
require_once __DIR__.'/account-session.php';

/** Validate an upstream continuation before it ever enters a server session.
 * Neither opaque proof token is sent to the browser or stored in JS. */
function web_factor_pending(array $data,string $origin,int $now): ?array {
    if(($data['mfaRequired']??null)!==true
        || array_key_exists('accountId',$data) || array_key_exists('accessToken',$data)
        || array_key_exists('refreshToken',$data))return null;
    foreach(['challenge','bindingToken'] as $key)
        if(!is_string($data[$key]??null)||!preg_match('/^[A-Za-z0-9_-]{32,128}$/D',$data[$key]))return null;
    $ttl=$data['expiresInSeconds']??null;
    if(!is_int($ttl)||$ttl<1||$ttl>180)return null;
    return ['challenge'=>$data['challenge'],'bindingToken'=>$data['bindingToken'],
            'origin'=>$origin,'expires'=>$now+$ttl,'attempts'=>0];
}
function web_factor_live(mixed $pending,string $origin,int $now): bool {
    return is_array($pending)&&isset($pending['challenge'],$pending['bindingToken'],$pending['origin'],$pending['expires'],$pending['attempts'])
       && is_string($pending['origin'])&&hash_equals($pending['origin'],$origin)
       && is_int($pending['expires'])&&$pending['expires']>$now
       && is_int($pending['attempts'])&&$pending['attempts']>=0&&$pending['attempts']<5;
}
function web_valid_factor_code(mixed $code): bool {return is_string($code)&&preg_match('/^[0-9]{6}$/D',$code)===1;}

function web_finish_primary(int $status,array $result,string $origin): never {
    if($status===202){
        $pending=web_factor_pending($result,$origin,time());
        if($pending===null)web_json(503,['code'=>'invalid_factor_response']);
        web_open_session(true);
        if(isset($_SESSION['account']))web_json(409,['code'=>'already_signed_in']);
        if(!session_regenerate_id(true))web_json(503,['code'=>'session_unavailable']);
        unset($_SESSION['passkey_pending']);
        $_SESSION['factor_pending']=$pending;
        web_json(202,['mfaRequired'=>true,'expiresInSeconds'=>max(1,$pending['expires']-time())]);
    }
    if($status!==200)web_json($status,['code'=>web_error_code($result)]);
    if(!web_session_valid($result))web_json(503,['code'=>'invalid_session_response']);
    web_open_session(true);
    if(!session_regenerate_id(true))web_json(503,['code'=>'session_unavailable']);
    unset($_SESSION['factor_pending'],$_SESSION['passkey_pending']);
    $_SESSION['account']=web_saved_session($result);
    web_json(200,['signedIn'=>true,'accountId'=>$result['accountId']]);
}

function web_factor_operation(string $operation,string $method,?array $body,string $origin): never {
    if($method!=='POST')web_json(405,['code'=>'method_not_allowed']);
    if(!web_open_session()||isset($_SESSION['account']))web_json(401,['code'=>'sign_in_required']);
    if($operation==='totp-cancel'){
        if($body!==[])throw new InvalidArgumentException();
        unset($_SESSION['factor_pending']);
        web_json(200,['cancelled'=>true]);
    }
    if($operation!=='totp-verify'||array_keys($body??[])!==['code']||!web_valid_factor_code($body['code']))throw new InvalidArgumentException();
    $pending=$_SESSION['factor_pending']??null;
    if(!web_factor_live($pending,$origin,time())){
        unset($_SESSION['factor_pending']);web_json(401,['code'=>'factor_expired']);
    }
    // Session lock serializes submission; charge locally before network I/O.
    // Server also persists per-challenge and account-wide attempts.
    $_SESSION['factor_pending']['attempts']++;
    [$status,$data]=web_upstream('/v1/auth/totp/verify','POST',[],['X-Device-Label: Mobster Web'],[
       'challenge'=>$pending['challenge'],'bindingToken'=>$pending['bindingToken'],'code'=>$body['code']]);
    if($status===401){
        if(!web_factor_live($_SESSION['factor_pending'],$origin,time())){
            unset($_SESSION['factor_pending']);web_json(401,['code'=>'factor_expired']);
        }
        web_json(401,['code'=>'invalid_factor']);
    }
    // Do not replay an ambiguous success, transport error or expired attempt.
    unset($_SESSION['factor_pending']);
    if($status!==200)web_json($status,['code'=>'factor_restart_required']);
    web_finish_primary($status,$data,$origin);
}
