<?php
declare(strict_types=1);
require __DIR__ . '/../public/gateway.php';
require __DIR__ . '/../public/routing.php';
function same($actual,$expected): void {
    if ($actual !== $expected) throw new RuntimeException(var_export([$actual,$expected],true));
}
function rejects(array $args, string $session=''): void {
    try { mobster_gateway_request($args,$session); }
    catch (InvalidArgumentException $e) { return; }
    throw new RuntimeException('Expected invalid request');
}
same(mobster_gateway_request(['operation'=>'feed','surface'=>'home'],'')[0],'/v1/feed');
same(mobster_gateway_request(['operation'=>'feed','surface'=>'music','cursor'=>'abc'],'xy.z')[2],['X-Feed-Session: xy.z']);
same(mobster_gateway_request(['operation'=>'search','q'=>'test','page'=>'0'],'')[1]['kind'],'video');
same(mobster_gateway_request(['operation'=>'search','q'=>'test','refresh'=>'1'],'')[1]['kind'],'refresh');
same(mobster_gateway_request(['operation'=>'music-playback','id'=>'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa'],'test')[0],'/v1/feed/music/aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa/playback');
rejects(['operation'=>'feed','url'=>'https://other.example']);
rejects(['operation'=>'feed','cursor'=>'abc']);
rejects(['operation'=>'feed','surface'=>'account']);
rejects(['operation'=>'feed','surface'=>['home']]);
rejects(['operation'=>'search','q'=>'x','cursor'=>'abc']);
rejects(['operation'=>'search','q'=>'x','page'=>'101']);
rejects(['operation'=>'music-playback','id'=>'x'],'test');
rejects(['operation'=>'feed'],"abc\r\nX-Fake: y");
$root=['HTTP_HOST'=>'mobster.online','REQUEST_URI'=>'/','REQUEST_METHOD'=>'GET'];
same(mobster_device_host($root+['HTTP_USER_AGENT'=>'Mozilla Android Mobile']), 'm.mobster.online');
same(mobster_device_host($root+['HTTP_USER_AGENT'=>'Mozilla iPad']), null);
same(mobster_device_host(array_replace($root,['HTTP_HOST'=>'m.mobster.online','HTTP_USER_AGENT'=>'Mozilla Chrome'])), 'mobster.online');
same(mobster_device_host(array_replace($root,['REQUEST_URI'=>'/.well-known/assetlinks.json','HTTP_USER_AGENT'=>'Mozilla Android Mobile'])),null);
same(mobster_device_host(array_replace($root,['HTTP_HOST'=>'invalid.example','HTTP_USER_AGENT'=>'Mozilla Android Mobile'])),null);
echo "18 gateway and host checks passed\n";

same(mobster_gateway_request(["operation"=>"topics"],"")[0],"/v1/topics");
same(mobster_gateway_request(["operation"=>"feed","surface"=>"topic","topicId"=>"aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"],"")[1]["topicId"],"aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa");
rejects(["operation"=>"feed","surface"=>"topic","topicId"=>"bad"]);
rejects(["operation"=>"feed","surface"=>"home","topicId"=>"aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"]);
echo "4 additional topic routing checks passed\n";
