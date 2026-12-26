<?php
declare(strict_types=1);
function web_uuid($id): string {
    if(!is_string($id)||!preg_match('/^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/iD',$id))throw new InvalidArgumentException();
    return $id;
}
/** All routes are explicit. Passwords and tokens never return through this mapping. */
function web_account_route(array $args,string $method,?array $body,string $feedSession=''): array {
    if(count($args)>4)throw new InvalidArgumentException();
    foreach($args as $v)if(!is_string($v)||strlen($v)>4096||preg_match('/[\x00-\x1f\x7f]/',$v))throw new InvalidArgumentException();
    $operation=$args['operation']??'';
    $keys=static function(array $allowed)use($args){if(array_diff(array_keys($args),array_merge(['operation'],$allowed)))throw new InvalidArgumentException();};
    $fields=static function(array $expected)use($body){if($body===null||array_diff(array_keys($body),$expected)||array_diff($expected,array_keys($body)))throw new InvalidArgumentException();};
    $str=static function($v,int $max,bool $blank=false):string{if(!is_string($v)||strlen($v)>$max||(!$blank&&trim($v)==='')||str_contains($v,"\0"))throw new InvalidArgumentException();return $v;};
    $page=static function(array $args):array{$q=['limit'=>'20'];if(!empty($args['cursor']))$q['cursor']=$args['cursor'];return $q;};
    $get=$method==='GET';$post=$method==='POST';$patch=$method==='PATCH';
    $h=[];
    if($feedSession!==''){
        if(!preg_match('/^[A-Za-z0-9_-]{20,256}$/D',$feedSession))throw new InvalidArgumentException();
        $h[]='X-Feed-Session: '.$feedSession;
    }
    if($operation==='profile'){
        $keys([]);if($get)return ['/v1/me/profile',[],[],null];
        if($patch){$fields(['displayName','bio']);$str($body['displayName'],320,true);$str($body['bio'],2000,true);return ['/v1/me/profile',[],[],$body];}
    }
    if($operation==='library'){
        $keys(['kind','cursor']);$kind=$args['kind']??'';
        if(!in_array($kind,['history','saved','liked','disliked'],true))throw new InvalidArgumentException();
        if($get)return ['/v1/me/library/'.$kind,$page($args),[],null];
        if($post&&!isset($args['cursor'])){
            $action=$body['action']??'';
            if($action==='clear'&&$kind==='history')$fields(['action']);
            elseif($action==='remove'){$fields(['action','url']);$str($body['url'],4096);}
            elseif($action==='put'){$fields(['action','url','title','thumbnail','uploader','platform']);foreach(['url','thumbnail']as $k)$str($body[$k],4096,$k==='thumbnail');$str($body['title'],1200);$str($body['uploader'],800,true);$str($body['platform'],320,true);}
            else throw new InvalidArgumentException();
            return ['/v1/me/library/'.$kind,[],[],$body];
        }
    }
    if($operation==='search-history'){
        $keys([]);if($get)return ['/v1/search/history',[],[],null];
        if($post){$action=$body['action']??'';if($action==='clear')$fields(['action']);elseif(in_array($action,['record','remove'],true)){$fields(['action','query']);$str($body['query'],2048);}else throw new InvalidArgumentException();return ['/v1/search/history',[],[],$body];}
    }
    if($operation==='posts'&&$get){$keys(['kind','cursor']);$kind=$args['kind']??'all';if(!in_array($kind,['all','mine'],true))throw new InvalidArgumentException();return [$kind==='mine'?'/v1/me/posts':'/v1/community/posts',$page($args),[],null];}
    if($operation==='create-post'&&$post){$keys([]);$fields(['body','requestId']);web_uuid($body['requestId']);$str($body['body'],8000);return ['/v1/social/posts',[],['Idempotency-Key: '.$body['requestId']],['postType'=>'text','body'=>$body['body'],'visibility'=>'public']];}
    if($operation==='reaction'&&$post){$keys([]);$fields(['postId','reaction']);web_uuid($body['postId']);if(!in_array($body['reaction'],['like','dislike','none'],true))throw new InvalidArgumentException();return ['/v1/community/likes',[],[],$body];}
    if($operation==='comments'){
        $keys(['id','cursor']);
        if($get){$q=$page($args);$q['postId']=web_uuid($args['id']??null);return ['/v1/community/comments',$q,[],null];}
        if($post&&empty($args['id'])&&empty($args['cursor'])){$fields(['action','postId','commentId','body']);if($body['action']!=='create')throw new InvalidArgumentException();web_uuid($body['postId']);web_uuid($body['commentId']);$str($body['body'],8000);return ['/v1/community/comments',[],[],$body];}
    }
    if($operation==='follow'&&$post){$keys([]);$fields(['targetId','following']);web_uuid($body['targetId']);if(!is_bool($body['following']))throw new InvalidArgumentException();return ['/v1/me/follow',[],[],$body];}
    if($operation==='people'&&$post){$keys([]);$fields(['query']);$str($body['query'],400);return ['/v1/community/accounts/search',[],[],$body];}
    if($operation==='public-profile'&&$get){$keys(['id']);return ['/v1/community/profiles/'.web_uuid($args['id']??null),[],[],null];}

    if($operation==='relationships'&&$get){
        $keys(['kind','id','cursor']);$kind=$args['kind']??'';
        if($kind==='blocked'){if(isset($args['id']))throw new InvalidArgumentException();return ['/v1/me/blocked',$page($args),[],null];}
        if(!in_array($kind,['followers','following','posts','assets'],true))throw new InvalidArgumentException();
        return ['/v1/community/profiles/'.web_uuid($args['id']??null).'/'.$kind,$page($args),[],null];
    }
    if($operation==='unblock'&&$post){$keys([]);$fields(['targetId']);web_uuid($body['targetId']);return ['/v1/me/block',[],[],['targetId'=>$body['targetId'],'blocked'=>false]];}
    if($operation==='hidden-creators'){
        $keys([]);if($get)return ['/v1/me/recommendations/hidden-creators',[],[],null];
        if($post){$fields(['key']);$str($body['key'],1120);return ['/v1/me/recommendations/hidden-creators',[],[],['action'=>'remove','keys'=>[$body['key']]]];}
    }
    if($operation==='subscriptions'&&$get){$keys(['after']);return ['/v1/me/subscriptions/external',empty($args['after'])?[]:['after'=>$args['after']],[],null];}
    if($operation==='uploads'&&$get){$keys([]);return ['/v1/me/uploads',['limit'=>'50'],[],null];}
    if($operation==='playlists'){
        $keys([]);
        if($get)return ['/v1/music/playlists',[],[],null];
        if($post){$action=$body['action']??'';
            if(in_array($action,['create','rename'],true)){$fields(['action','playlistId','name']);$str($body['name'],320);}
            elseif($action==='delete')$fields(['action','playlistId']);
            elseif(in_array($action,['add','remove'],true)){$fields(['action','playlistId','contentId']);web_uuid($body['contentId']);if($action==='add'&&$feedSession==='')throw new InvalidArgumentException();}
            else throw new InvalidArgumentException();
            web_uuid($body['playlistId']);return ['/v1/music/playlists',[],$h,$body];
        }
    }
    if($operation==='playlist-tracks'&&$get){$keys(['id','cursor']);return ['/v1/music/playlists/'.web_uuid($args['id']??null).'/tracks',$page($args),$h,null];}
    if($operation==='music-library'&&$get){$keys(['kind','cursor']);$kind=$args['kind']??'';if(!in_array($kind,['recent','saved','liked'],true))throw new InvalidArgumentException();return ['/v1/music/library/'.$kind,$page($args),$h,null];}
    if($operation==='notifications'){
        $keys(['cursor']);if($get)return ['/v1/me/notifications',$page($args),[],null];
        if($post&&!isset($args['cursor'])){$fields(['id','action']);web_uuid($body['id']);if(!in_array($body['action'],['read','unread','dismiss'],true))throw new InvalidArgumentException();return ['/v1/me/notifications',[],[],$body];}
    }
    if($operation==='native-media'&&$post){$keys(['id','kind']);$fields([]);$kind=$args['kind']??'';if(!in_array($kind,['media','assets'],true))throw new InvalidArgumentException();return ['/v1/community/'.$kind.'/'.web_uuid($args['id']??null),[],[],[]];}
    throw new InvalidArgumentException();
}
