<?php
declare(strict_types=1);
require_once __DIR__.'/../public/factor-web.php';
function factor_check(bool $ok):void{if(!$ok)throw new RuntimeException('factor check failed');}
$now=1000;$origin='https://mobster.online';
$input=['mfaRequired'=>true,'challenge'=>str_repeat('a',43),'bindingToken'=>str_repeat('b',43),'expiresInSeconds'=>180];
$p=web_factor_pending($input,$origin,$now);
factor_check(is_array($p));
factor_check(web_factor_live($p,$origin,$now+179));
factor_check(!web_factor_live($p,$origin,$now+180));
factor_check(!web_factor_live($p,'https://m.mobster.online',$now));
factor_check(!web_factor_live(array_replace($p,['attempts'=>5]),$origin,$now));
factor_check(web_factor_pending($input+['accountId'=>'x'],$origin,$now)===null);
factor_check(web_factor_pending($input+['accessToken'=>null],$origin,$now)===null);
factor_check(web_factor_pending(array_replace($input,['expiresInSeconds'=>181]),$origin,$now)===null);
factor_check(web_factor_pending(array_replace($input,['challenge'=>'short']),$origin,$now)===null);
factor_check(web_valid_factor_code('012345'));
factor_check(!web_valid_factor_code('１２３４５６'));
factor_check(!web_valid_factor_code(123456));
factor_check(!web_valid_factor_code('12345'));
echo "13 authenticator continuation checks passed\n";
