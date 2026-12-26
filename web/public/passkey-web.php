<?php
declare(strict_types=1);
require_once __DIR__.'/account-session.php';
require_once __DIR__.'/account-routes.php';

function web_current_origin(array $server): ?string {
    $host=strtolower($server['HTTP_HOST']??'');
    return in_array($host,['mobster.online','m.mobster.online'],true)?'https://'.$host:null;
}
function web_related_origin_ready(?string $origin): bool {
    if($origin===null)return false;
    [$status,$payload]=web_upstream('/.well-known/webauthn');
    return $status===200&&is_array($payload['origins']??null)&&in_array($origin,$payload['origins'],true);
}
/** Additional exact-browser-origin binding; server verifies signature, challenge, RP and user verification. */
function web_assertion_from_origin(array $credential,string $origin): bool {
    $encoded=$credential['response']['clientDataJSON']??null;
    if(!is_string($encoded)||strlen($encoded)>16384||!preg_match('/^[A-Za-z0-9_-]+$/D',$encoded))return false;
    $raw=base64_decode(strtr($encoded,'-_','+/'),true);
    if(!is_string($raw))return false;
    try{$data=json_decode($raw,true,16,JSON_THROW_ON_ERROR);}
    catch(JsonException $e){return false;}
    return is_array($data)&&($data['type']??null)==='webauthn.get'&&($data['origin']??null)===$origin
        &&($data['crossOrigin']??false)===false;
}
function web_passkey_operation(string $operation,string $method,?array $body): never {
    $origin=web_current_origin($_SERVER);
    if($operation==='passkey-status'&&$method==='GET'){
        web_json(200,['available'=>web_related_origin_ready($origin)]);
    }
    if($method!=='POST'||$origin===null)web_json(400,['code'=>'invalid_request']);
    if(web_open_session()&&isset($_SESSION['account']))web_json(409,['code'=>'already_signed_in']);
    if($operation==='passkey-options'){
        if($body!==[])throw new InvalidArgumentException();
        if(!web_related_origin_ready($origin))web_json(503,['code'=>'passkey_web_unavailable']);
        [$status,$data]=web_upstream('/v1/auth/passkeys/authentication/options','POST',[],[],[]);
        if($status!==200)web_json($status,['code'=>web_error_code($data)]);
        $id=web_uuid($data['challengeId']??null);
        $rp=parse_url(MOBSTER_API_ORIGIN,PHP_URL_HOST);
        if(!is_array($data['publicKey']??null)||($data['publicKey']['rpId']??null)!==$rp)web_json(503,['code'=>'invalid_passkey_options']);
        web_open_session(true);
        $_SESSION['passkey_pending']=['challengeId'=>$id,'origin'=>$origin,'expires'=>time()+300];
        web_json(200,['challengeId'=>$id,'publicKey'=>$data['publicKey']]);
    }
    if($operation==='passkey-verify'){
        if(array_diff(array_keys($body??[]),['challengeId','credential'])||count($body??[])!==2||!is_array($body['credential']??null))throw new InvalidArgumentException();
        $id=web_uuid($body['challengeId']??null);
        $pending=$_SESSION['passkey_pending']??null;
        unset($_SESSION['passkey_pending']); // one-shot browser ceremony, including failed verification
        if(!is_array($pending)||($pending['challengeId']??null)!==$id||($pending['origin']??null)!==$origin||($pending['expires']??0)<=time()
            ||!web_assertion_from_origin($body['credential'],$origin))web_json(401,['code'=>'invalid_passkey']);
        [$status,$data]=web_upstream('/v1/auth/passkeys/authentication/verify','POST',[],['X-Device-Label: Mobster Web'],['challengeId'=>$id,'credential'=>$body['credential']]);
        if($status!==200)web_json($status,['code'=>web_error_code($data)]);
        if(!web_session_valid($data))web_json(503,['code'=>'invalid_session_response']);
        if(!session_regenerate_id(true))web_json(503,['code'=>'session_unavailable']);
        $_SESSION['account']=web_saved_session($data);
        web_json(200,['signedIn'=>true,'accountId'=>$data['accountId']]);
    }
    web_json(400,['code'=>'invalid_request']);
}
