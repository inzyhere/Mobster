<?php
declare(strict_types=1);
require_once __DIR__.'/../public/account-session.php';
require_once __DIR__.'/../public/account-routes.php';
function check($ok):void{if(!$ok)throw new RuntimeException('account check failed');}
function rejected(callable $action):void{try{$action();}catch(InvalidArgumentException){return;}throw new RuntimeException('expected rejection');}
$uuid='aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa';
$headers=['HTTP_HOST'=>'mobster.online','HTTP_ORIGIN'=>'https://mobster.online','HTTP_X_MOBSTER_WEB'=>'1'];
check(web_origin_allowed($headers));
check(!web_origin_allowed(array_replace($headers,['HTTP_ORIGIN'=>'https://evil.example'])));
check(!web_origin_allowed(array_replace($headers,['HTTP_X_MOBSTER_WEB'=>''])));
check(!web_origin_allowed(array_replace($headers,['HTTP_HOST'=>'evil.example','HTTP_ORIGIN'=>'https://evil.example'])));
check(web_origin_allowed(array_replace($headers,['HTTP_HOST'=>'m.mobster.online','HTTP_ORIGIN'=>'https://m.mobster.online'])));
check(web_account_route(['operation'=>'profile'],'GET',null)[0]==='/v1/me/profile');
check(web_account_route(['operation'=>'profile'],'PATCH',['displayName'=>'Test','bio'=>''])[3]['displayName']==='Test');
check(web_account_route(['operation'=>'library','kind'=>'saved'],'GET',null)[0]==='/v1/me/library/saved');
check(web_account_route(['operation'=>'notifications'],'POST',['id'=>$uuid,'action'=>'read'])[0]==='/v1/me/notifications');
check(web_account_route(['operation'=>'native-media','kind'=>'media','id'=>$uuid],'POST',[])[0]==='/v1/community/media/'.$uuid);
check(web_account_route(['operation'=>'create-post'],'POST',['body'=>'Test','requestId'=>$uuid])[2]===['Idempotency-Key: '.$uuid]);
check(web_account_route(['operation'=>'comments','id'=>$uuid],'GET',null)[1]['postId']===$uuid);
check(web_account_route(['operation'=>'playlists'],'POST',['action'=>'add','playlistId'=>$uuid,'contentId'=>$uuid],str_repeat('a',30))[2]===['X-Feed-Session: '.str_repeat('a',30)]);
rejected(fn()=>web_account_route(['operation'=>'profile','url'=>'https://evil.example'],'GET',null));
rejected(fn()=>web_account_route(['operation'=>'search-history'],'POST',['action'=>'disable']));
rejected(fn()=>web_account_route(['operation'=>'library','kind'=>'admin'],'GET',null));
rejected(fn()=>web_account_route(['operation'=>'playlists'],'POST',['action'=>'add','playlistId'=>$uuid,'contentId'=>$uuid]));
rejected(fn()=>web_account_route(['operation'=>'native-media','kind'=>'../../../admin','id'=>$uuid],'POST',[]));
rejected(fn()=>web_account_route(['operation'=>'create-post'],'POST',['body'=>'Test','requestId'=>'bad']));
rejected(fn()=>web_account_route(['operation'=>'profile'],'PATCH',['displayName'=>'Name','bio'=>'','accountId'=>$uuid]));
$data=['accountId'=>$uuid,'accessToken'=>str_repeat('a',43),'refreshToken'=>str_repeat('b',43),'expiresAt'=>gmdate('c',time()+300),'refreshExpiresAt'=>gmdate('c',time()+1000),'extra'=>'private'];
check(web_session_valid($data));
check(!web_session_valid($data,'bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb'));
check(!web_session_valid(array_replace($data,['refreshToken'=>"bad\r\n"])));
check(!web_session_valid(array_replace($data,['expiresAt'=>gmdate('c',time()-1)])));
check(!isset(web_saved_session($data)['extra']));
// Verify inherited shared-host defaults cannot produce a Domain cookie or
// permit session IDs outside cookies. No external HTTP calls or real tokens.
$fixtureDir=sys_get_temp_dir().'/mobster-session-'.bin2hex(random_bytes(8));
check(mkdir($fixtureDir,0700));
$previousPath=ini_get('session.save_path');
try{
    check(ini_set('session.save_path',$fixtureDir)!==false);
    // An auto-started or mismatched pre-existing session must not be adopted.
    session_name('unrelatedSessionFixture');
    check(session_start());
    $rejected=false;
    try{web_open_session(true);}catch(RuntimeException $e){$rejected=true;}
    check($rejected);
    check(session_destroy());
    session_id('');
    ini_set('session.cookie_domain','.mobster.online');
    ini_set('session.use_strict_mode','0');
    ini_set('session.use_cookies','0');
    ini_set('session.use_only_cookies','0');
    ini_set('session.use_trans_sid','1');
    check(web_open_session(true));
    check(web_open_session());
    $cookie=session_get_cookie_params();
    check($cookie['domain']===''&&$cookie['path']==='/'&&$cookie['lifetime']===0);
    check($cookie['secure']===true&&$cookie['httponly']===true&&$cookie['samesite']==='Lax');
    check(session_name()===WEB_SESSION_COOKIE&&session_cache_limiter()==='nocache');
    check(ini_get('session.use_strict_mode')==='1'&&ini_get('session.use_cookies')==='1');
    check(ini_get('session.use_only_cookies')==='1'&&ini_get('session.use_trans_sid')==='0');
}finally{
    if(session_status()===PHP_SESSION_ACTIVE){$_SESSION=[];session_destroy();}
    ini_set('session.save_path',$previousPath);
    foreach(glob($fixtureDir.'/sess_*')?:[] as $file)unlink($file);
    rmdir($fixtureDir);
}
echo "Session, origin, route and host-only cookie checks passed\n";
require_once __DIR__.'/../public/passkey-web.php';
$origin='https://mobster.online';
$encode=static fn($v)=>rtrim(strtr(base64_encode(json_encode($v)),'+/','-_'),'=');
$credential=static fn($o,$cross=false)=>['response'=>['clientDataJSON'=>$encode(['type'=>'webauthn.get','origin'=>$o,'crossOrigin'=>$cross])]];
check(web_assertion_from_origin($credential($origin),$origin));
check(!web_assertion_from_origin($credential('https://m.mobster.online'),$origin));
check(!web_assertion_from_origin($credential($origin,true),$origin));
check(!web_assertion_from_origin(['response'=>['clientDataJSON'=>'not valid']],$origin));
check(web_current_origin(['HTTP_HOST'=>'m.mobster.online'])==='https://m.mobster.online');
check(web_current_origin(['HTTP_HOST'=>'evil.example'])===null);
echo "6 passkey browser binding checks passed\n";
