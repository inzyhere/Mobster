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
echo "25 session, origin and route checks passed\n";
