<?php
declare(strict_types=1);
require_once __DIR__.'/account-session.php';
require_once __DIR__.'/account-routes.php';
require_once __DIR__.'/passkey-web.php';
require_once __DIR__.'/factor-web.php';
web_headers();
$method=$_SERVER['REQUEST_METHOD']??'';
if(!in_array($method,['GET','POST','PATCH'],true))web_json(405,['code'=>'method_not_allowed']);
if($method!=='GET'&&!web_origin_allowed($_SERVER))web_json(403,['code'=>'origin_rejected']);
$operation=$_GET['operation']??'';
try{
    $body=$method==='GET'?null:web_body();
    if(count($_GET)===1&&in_array($operation,['passkey-status','passkey-options','passkey-verify'],true))web_passkey_operation($operation,$method,$body);
    if(count($_GET)===1&&in_array($operation,['totp-verify','totp-cancel','totp-recovery-options','totp-recovery-verify','totp-reset-options','totp-reset-confirm'],true)){
        if(!web_origin_allowed($_SERVER))web_json(403,['code'=>'origin_rejected']);
        web_factor_operation($operation,$method,$body,$_SERVER['HTTP_ORIGIN']);
    }
    if($operation==='session'&&$method==='GET'&&count($_GET)===1){
        $active=web_open_session()&&isset($_SESSION['account']['accountId']);
        web_json(200,['signedIn'=>$active,'accountId'=>$active?$_SESSION['account']['accountId']:null]);
    }
    if($operation==='login'&&$method==='POST'&&count($_GET)===1){
        if(array_keys($body)!==['username','password']&&array_keys($body)!==['password','username'])throw new InvalidArgumentException();
        if(!is_string($body['username'])||!is_string($body['password'])||strlen($body['username'])>128||strlen($body['password'])>2048||trim($body['username'])==='')throw new InvalidArgumentException();
        if(web_open_session()&&isset($_SESSION['account']))web_json(409,['code'=>'already_signed_in']);
        if(session_status()===PHP_SESSION_ACTIVE)unset($_SESSION['factor_pending'],$_SESSION['passkey_pending'],$_SESSION['factor_reset']);
        [$status,$result]=web_upstream('/v1/auth/username-sessions','POST',[],['X-Device-Label: Mobster Web','X-Mobster-Authenticator: 1'],['username'=>$body['username'],'password'=>$body['password']]);
        web_finish_primary($status,$result,$_SERVER['HTTP_ORIGIN']);
    }
    if($operation==='logout'&&$method==='POST'&&count($_GET)===1&&$body===[]){
        if(!web_open_session()||!isset($_SESSION['account']))web_json(200,['signedIn'=>false,'revoked'=>true]);
        // Attempt revocation with current valid bearer; if expired, refresh once before logout.
        $authorization=web_auth_headers(true);
        [$status,$result]=web_upstream('/v1/auth/logout','POST',[],$authorization,[]);
        web_forget_session();
        web_json(200,['signedIn'=>false,'revoked'=>$status===200]);
    }
    [$path,$query,$headers,$payload]=web_account_route($_GET,$method,$body,$_SERVER['HTTP_X_FEED_SESSION']??'');
    $auth=web_auth_headers(true);
    [$status,$data]=web_upstream($path,$method,$query,array_merge($auth,$headers),$payload);
    if($status===401){web_forget_session();web_json(401,['code'=>'session_expired']);}
    if($status>=400)web_json($status,['code'=>web_error_code($data)]);
    web_json($status,$data);
}catch(InvalidArgumentException|JsonException $e){web_json(400,['code'=>'invalid_request']);}
catch(Throwable $e){web_json(503,['code'=>'service_unavailable']);}
