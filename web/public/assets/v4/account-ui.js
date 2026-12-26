import {safeUrl} from '../core.js';
import {passkeySupported,signInWithPasskey} from './passkey-web.js';
export function createAccountUI({state,el,make,svg,message,storage,submitSearch,switchView,closePlayer,play,thumbnail,nativeFeedCard}){
  const account={id:null,ready:false,generation:0};
  let dialogGeneration=0;let libraryGeneration=0;
  function errorText(e){
    const code=String(e?.message||'');
    if(code==='sign_in_required'||code==='session_expired'||code==='account_changed')return 'Your session changed. Please sign in again.';
    if(code==='invalid_credentials'||code==='invalid_login'||code==='authentication_failed')return 'Username or password was not accepted.';
    return 'Couldn’t complete this request. Try again.';
  }
  async function request(operation,{method='GET',params={},body,session='',accountRequired=true}={}){
    const expected=account.id;
    if(accountRequired&&!expected)throw Error('sign_in_required');
    const url=new URL('/account.php',location.origin);url.searchParams.set('operation',operation);
    for(const [key,value]of Object.entries(params))if(value!=null&&value!=='')url.searchParams.set(key,String(value));
    const headers={Accept:'application/json','X-Mobster-Web':'1'};
    if(expected&&accountRequired)headers['X-Mobster-Account']=expected;
    if(session)headers['X-Feed-Session']=session;
    if(body!==undefined)headers['Content-Type']='application/json';
    const response=await fetch(url,{method,headers,credentials:'same-origin',cache:'no-store',referrerPolicy:'no-referrer',...(body===undefined?{}:{body:JSON.stringify(body)})});
    const data=await response.json().catch(()=>null);
    if(!response.ok||!data||Array.isArray(data)){
      const code=data?.code||'request_failed';
      if(accountRequired&&account.id===expected&&['session_expired','account_changed','sign_in_required','session_refresh_unavailable'].includes(code)){setIdentity(null);closePlayer();if(el('detail-dialog').open)el('detail-dialog').close();switchView('account');}
      throw Error(code);
    }
    if(accountRequired&&expected!==account.id)throw Error('account_changed');
    return data;
  }
  function setIdentity(id){
    account.id=typeof id==='string'?id:null;document.body.classList.toggle('is-guest',!account.id);
    account.generation++;
    el('identity-label').textContent=account.id?'Signed in':'Guest browsing';
  }
  async function bootstrap(){
    try{const data=await request('session',{accountRequired:false});setIdentity(data.signedIn?data.accountId:null);}
    catch{setIdentity(null);}
    account.ready=true;
  }
  function button(text,fn,cls='quiet'){
    const b=make('button',cls,text);b.type='button';
    b.addEventListener('click',async()=>{if(b.disabled)return;b.disabled=true;try{await fn();}catch(e){if(el('detail-dialog').open)dialogError(e);else message(errorText(e));}finally{b.disabled=false;}});
    return b;
  }
  function field(label,type='text',max=100){
    const l=make('label','',label);const input=make(type==='textarea'?'textarea':'input');
    if(type!=='textarea')input.type=type;input.maxLength=max;l.append(input);return [l,input];
  }
  function actionRow(label,fn,icon){const b=button(label,fn,'account-link');if(icon)b.prepend(svg(icon));b.append(svg('arrow'));return b;}
  function section(title){const s=make('section');s.append(make('h2','section-title',title));return s;}
  function formMsg(form){const n=make('p','form-note');n.setAttribute('role','status');form.append(n);return n;}
  function page(){el('content').replaceChildren();el('content').className='account-page';return el('content');}
  function loginForm(parent){
    document.body.dataset.authStep='choices';
    const intro=make('div','auth-intro');intro.append(make('h2','','Mobster'),make('h3','','Your account'),make('p','muted','Sign in or create an account to continue.'));const choices=make('div','auth-choices');parent.append(intro,choices);
    const f=make('form','form-stack'),[u,username]=field('Username','text',64),[p,password]=field('Password','password',256);
    username.required=true;username.autocomplete='username';password.required=true;password.autocomplete='current-password';
    const submit=make('button','primary','Sign in');submit.type='submit';f.append(u,p,submit);
    const status=formMsg(f);
    f.addEventListener('submit',async e=>{
      e.preventDefault();if(submit.disabled)return;submit.disabled=true;status.textContent='Signing in…';
      try{const r=await request('login',{method:'POST',body:{username:username.value.trim(),password:password.value},accountRequired:false});password.value='';setIdentity(r.accountId);closePlayer();switchView('account');}
      catch(err){password.value='';status.textContent=errorText(err);}finally{submit.disabled=false;}
    });
    const note=make('p','form-note','Existing password sign-in is available. Passkey-only web sign-in requires browser and server related-origin support. Your Android account is unchanged.');
    f.hidden=true;note.hidden=true;const passwordChoice=actionRow('Use my password',()=>{intro.replaceChildren(make('h2','','Mobster'),make('h3','','Sign in with password'));choices.hidden=true;f.hidden=false;note.hidden=false;backChoice.hidden=false;document.body.dataset.authStep='password';username.focus();},'person');choices.append(actionRow('Create account',()=>{const {root}=dialog('Create account','page');root.append(make('h2','section-title','Verify your mobile number'),make('p','muted','New account creation is awaiting SMS verification service. Existing accounts can sign in.'));},'add_box'),passwordChoice);const backChoice=button('Back to sign-in options',()=>{parent.replaceChildren();loginForm(parent);},'quiet');backChoice.hidden=true;parent.append(f,note,backChoice);
    const generation=state.generation;
    void (async()=>{
      try{
        if(!await passkeySupported())return;
        const capability=await request('passkey-status',{accountRequired:false});
        if(!capability.available||state.generation!==generation||account.id)return;
        const passkey=button('Use a passkey',async()=>{
          try{const r=await signInWithPasskey(request);setIdentity(r.accountId);closePlayer();switchView('account');}
          catch(e){status.textContent=e.name==='NotAllowedError'?'Passkey sign-in cancelled or unavailable. Try again.':errorText(e);}
        },'primary');
        passkey.className='account-link';passkey.prepend(svg('passkey'));passkey.append(svg('arrow'));choices.prepend(passkey);note.textContent='Use your existing Mobster passkey or password. New account creation requires verified mobile signup.';
      }catch{}
    })();
  }
  function profileHeader(profile){
    const row=make('div','account-profile'),avatar=make('div','account-avatar'),url=safeUrl(profile.avatarUrl,{media:true});
    if(url){const img=make('img');img.alt='';img.referrerPolicy='no-referrer';img.src=url;img.addEventListener('error',()=>img.replaceWith(svg('person')),{once:true});avatar.append(img);}else avatar.append(svg('person'));
    const identity=make('div');identity.append(make('p','account-stat',profile.displayName||profile.username||'Mobster member'));
    if(profile.username)identity.append(make('p','muted','@'+profile.username));
    if(profile.bio)identity.append(make('p','',profile.bio));
    row.append(avatar,identity);return row;
  }
  function editProfile(profile,parent){
    const f=make('form','form-stack'),[dl,display]=field('Display name','text',80),[bl,bio]=field('Bio','textarea',500);
    display.value=profile.displayName||'';bio.value=profile.bio||'';const save=make('button','primary','Save profile');save.type='submit';f.append(dl,bl,save);
    const status=formMsg(f);f.addEventListener('submit',async e=>{e.preventDefault();if(save.disabled)return;save.disabled=true;try{await request('profile',{method:'PATCH',body:{displayName:display.value,bio:bio.value}});status.textContent='Profile saved.';if(el('detail-dialog').open)el('detail-dialog').close();await renderAccount();}catch(err){status.textContent=errorText(err);}finally{save.disabled=false;}});
    parent.append(f);
  }
  async function renderAccount(){
    const generation=state.generation;const parent=page();
    el('refresh').hidden=true;message('');
    if(!account.id){el('subtitle').textContent='Your account, library and activity.';loginForm(parent);return;}
    delete document.body.dataset.authStep;el('subtitle').textContent='Manage your Mobster account.';
    try{
      const profile=await request('profile');if(state.generation!==generation||state.view!=='account')return;
      if(profile.accountId!==account.id)throw Error('account_changed');
      parent.append(profileHeader(profile));
      const counts=make('div','profile-counts');
      for(const [label,key]of [['Followers','followerCount'],['Following','followingCount'],['Published','publishedCount']]){
        if(Number.isInteger(profile[key])){const n=make('span','');n.append(make('strong','',profile[key]),document.createTextNode(' '+label));counts.append(n);}
      }parent.append(counts);
      const tools=make('div','account-actions');tools.append(button('Edit profile',()=>{const {root}=dialog('Edit profile','page');root.append(profileHeader(profile));editProfile(profile,root);},'secondary'),button('Library',()=>location.hash='history','secondary'));parent.append(tools);
      const activities=section('Your activity');
      activities.append(actionRow('Followers',()=>showRelationships('followers',account.id),'person'),actionRow('Following',()=>showRelationships('following',account.id),'person'),actionRow('Blocked accounts',()=>showRelationships('blocked'),'person'),actionRow('Hidden creators',()=>showCollection('hidden-creators','Hidden creators'),'person'),actionRow('Subscriptions',()=>showCollection('subscriptions','Subscriptions'),'person'),actionRow('My uploads',()=>showCollection('uploads','My uploads'),'upload'),actionRow('History & saved videos',()=>location.hash='history','history'),actionRow('Music playlists',()=>showPlaylists(),'playlist_play'),actionRow('Saved music',()=>showMusicLibrary(),'music_note'),actionRow('My posts',()=>showPosts('mine'),'image'),actionRow('Community posts',()=>showPosts('all'),'chat_bubble'),actionRow('Find people',()=>showPeople(),'search'),actionRow('Notifications',()=>showNotifications(),'notifications'),actionRow('Settings',()=>location.hash='settings','settings'),actionRow('Public profile',()=>showPerson(account.id),'person'),actionRow('Account security',()=>showSecurity(),'passkey'));parent.append(activities);
      parent.append(button('Sign out',async()=>{const r=await request('logout',{method:'POST',body:{}});setIdentity(null);closePlayer();switchView('account');if(!r.revoked)message('Signed out of this browser','The server did not confirm revocation.');}));
    }catch(e){if(state.generation===generation)message('Couldn’t load account',errorText(e),true);}
  }
  function dialog(title,mode='page'){
    el('detail-dialog').dataset.mode=mode;
    dialogGeneration++;
    el('dialog-title').textContent=title;el('dialog-content').replaceChildren();el('dialog-status').textContent='';
    if(!el('detail-dialog').open)el('detail-dialog').showModal();
    return {root:el('dialog-content'),generation:dialogGeneration};
  }
  function dialogActive(g){return g===dialogGeneration&&el('detail-dialog').open;}
  el('dialog-close').addEventListener('click',()=>el('detail-dialog').close());
  el('detail-dialog').addEventListener('close',()=>{dialogGeneration++;el('dialog-content').replaceChildren();});
  function dialogError(e){el('dialog-status').textContent=errorText(e);}
  function libraryRow(row,kind,rerender){
    const n=make('div','account-row library-media'),url=safeUrl(row.url),title=row.title||'Video';n.append(thumbnail(row.thumbnail,'video'));
    const ref=url&&new URL(url),match=ref?.pathname.match(/^\/v1\/community\/(media|assets)\/([0-9a-f-]{36})$/i);
    if(match&&ref.protocol==='https:'&&['mobster-platform-api-3kk4.onrender.com','mobster-platform-api.onrender.com'].includes(ref.hostname)&&!ref.search&&!ref.hash){
      n.append(button(title,async()=>{const r=await request('native-media',{method:'POST',params:{kind:match[1],id:match[2]},body:{}});const grant=safeUrl(r.url,{media:true});if(!grant||!['video','audio'].includes(r.mediaType))throw Error('media_unavailable');await play({title,mediaType:r.mediaType,mediaUrl:grant,creatorName:row.uploader,contentId:match[2],postId:match[1]==='media'?match[2]:null});},'account-link'));
    }else if(url){const a=make('a','',title);a.href=url;a.rel='noopener noreferrer';a.target='_blank';a.setAttribute('aria-label','Open '+title);n.append(a);}else n.append(make('span','',title));
    n.append(button('Remove',async()=>{await request('library',{method:'POST',params:{kind},body:{action:'remove',url:row.url}});await rerender();}));return n;
  }
  async function renderLibrary(kind='search'){
    const token=++libraryGeneration;const generation=state.generation,root=page();el('refresh').hidden=true;
    const isSigned=!!account.id;el('subtitle').textContent=isSigned?'Synced to your Mobster account.':'Recent searches are stored on this browser only.';
    const tabs=make('div','tabs'),body=make('div','collection-list');root.append(tabs,body);
    const options=isSigned?[['search','Recent searches'],['history','Watch history'],['saved','Saved'],['liked','Liked'],['disliked','Disliked']]:[['search','Recent searches']];
    if(!isSigned&&kind!=='search')kind='search';
    for(const [key,label]of options){const b=button(label,()=>renderLibrary(key));b.setAttribute('aria-selected',String(key===kind));tabs.append(b);}
    const active=()=>token===libraryGeneration&&generation===state.generation&&state.view==='history';
    message('');
    try{
      if(kind==='search'){
        const rows=isSigned?(await request('search-history')).queries:storage.get('mobster.searchHistory',[]).filter(x=>x&&typeof x.query==='string'&&Date.now()-x.at<90*86400000).slice(0,30).map(x=>x.query);
        if(!active())return;
        if(!Array.isArray(rows)||!rows.length){body.append(make('p','muted','No recent searches.'));return;}
        const clear=button('Clear recent searches',async()=>{if(isSigned)await request('search-history',{method:'POST',body:{action:'clear'}});else storage.set('mobster.searchHistory',[]);await renderLibrary(kind);});body.append(clear);
        for(const query of rows){if(typeof query!=='string')continue;const n=make('div','history-row');n.append(svg('history'),button(query,()=>submitSearch(query,true)),button('Remove',async()=>{if(isSigned)await request('search-history',{method:'POST',body:{action:'remove',query}});else storage.set('mobster.searchHistory',storage.get('mobster.searchHistory',[]).filter(x=>x.query!==query));await renderLibrary(kind);}));body.append(n);}
        return;
      }
      async function fetchPage(cursor){
        const data=await request('library',{params:{kind,cursor}});if(!active())return;
        if(!Array.isArray(data.items))throw Error('invalid_response');
        if(!cursor&&data.items.length===0)body.append(make('p','muted','Nothing here yet.'));
        if(!cursor&&kind==='history'&&data.items.length>0)body.append(button('Clear watch history',async()=>{await request('library',{method:'POST',params:{kind},body:{action:'clear'}});await renderLibrary(kind);}));
        for(const row of data.items)body.append(libraryRow(row,kind,()=>renderLibrary(kind)));
        if(data.nextCursor){const more=button('Load more',async()=>{await fetchPage(data.nextCursor);more.remove()});body.append(more);}
      }
      await fetchPage();
    }catch(e){if(active())body.append(make('p','muted',errorText(e)));}
  }
  async function recordSearch(query){
    if(account.id){try{await request('search-history',{method:'POST',body:{action:'record',query}});}catch(e){if(state.view==='search')message('','Search history couldn’t sync.');}}
  }
  function externalControls(node,result){
    if(!account.id)return;
    const controls=make('div','inline-actions');
    const url=safeUrl(result.url);if(!url)return;
    controls.append(button('Save',async()=>{await request('library',{method:'POST',params:{kind:'saved'},body:{action:'put',url,title:String(result.title||'Video').slice(0,300),thumbnail:safeUrl(result.thumbnail_url,{media:true})||'',uploader:String(result.domain||'').slice(0,200),platform:'Web'}});message('','Saved to your Mobster library.');}));
    node.append(controls);
  }
  function nativeReference(item){
    if(item.mediaType!=='video')return null;
    const id=item.postId||item.contentId;
    if(typeof id!=='string'||!(/^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i.test(id)))return null;
    return 'https://mobster-platform-api-3kk4.onrender.com/v1/community/'+(item.postId?'media':'assets')+'/'+id;
  }
  function nativeEntry(item){
    const url=nativeReference(item);return url?{action:'put',url,title:String(item.title||'Video').slice(0,300),thumbnail:'',uploader:String(item.creatorName||'').slice(0,200),platform:'Mobster'}:null;
  }
  async function recordPlayback(item){
    const entry=nativeEntry(item);if(!account.id||!entry)return;
    try{await request('library',{method:'POST',params:{kind:'history'},body:entry});}catch(e){if(el('player-status'))el('player-status').textContent='Watch history couldn’t sync.';}
  }
  function nativeSave(node,item){
    const entry=nativeEntry(item);if(!account.id||!entry)return;
    node.append(button('Save',async()=>{await request('library',{method:'POST',params:{kind:'saved'},body:entry});message('','Saved to your Mobster library.');}));
  }
  function communityControls(node,item){
    if(!account.id||!item.postId)return;
    const actions=make('div','inline-actions');let liked=item.liked===true||item.viewerLiked===true;
    const like=button('Like',async()=>{const r=await request('reaction',{method:'POST',body:{postId:item.postId,reaction:liked?'none':'like'}});liked=!!r.liked;like.textContent=liked?'Liked':'Like';like.setAttribute('aria-pressed',String(liked));if(Number.isInteger(r.likeCount))like.textContent+=' · '+r.likeCount;});like.setAttribute('aria-pressed',String(liked));if(liked)like.textContent='Liked';
    actions.append(like,button('Comments',()=>showComments(item.postId)));
    node.append(actions);
  }
  async function showComments(postId){
    const {root,generation}=dialog('Comments','sheet');
    const list=make('div','collection-list'),f=make('form','form-stack'),[label,input]=field('Write a comment','textarea',2000),send=make('button','primary','Post comment');send.type='submit';input.required=true;f.append(label,send);f.className='comment-composer';root.append(list,f);
    let commentId=crypto.randomUUID();
    async function load(cursor){
      const data=await request('comments',{params:{id:postId,cursor}});if(!dialogActive(generation))return;
      if(!cursor)list.replaceChildren();
      if(!cursor&&!data.items?.length)list.append(make('p','muted','No comments yet.'));
      for(const row of data.items||[]){const n=make('article','comment');n.append(make('strong','',row.authorName||row.username||'Member'),make('p','',row.body||''));if(row.state==='pending')n.append(make('p','form-note','Awaiting moderation'));list.append(n);}
      if(data.nextCursor){const more=button('More comments',async()=>{await load(data.nextCursor);more.remove()});list.append(more);}
    }
    f.addEventListener('submit',async e=>{e.preventDefault();if(send.disabled)return;send.disabled=true;try{await request('comments',{method:'POST',body:{action:'create',postId,commentId,body:input.value}});commentId=crypto.randomUUID();input.value='';await load();}catch(e){dialogError(e);}finally{send.disabled=false;}});
    try{await load();}catch(e){dialogError(e);}
  }
  async function showPosts(kind){
    const {root,generation}=dialog(kind==='mine'?'My posts':'Community posts');
    if(kind==='mine'){
      const f=make('form','form-stack compose-area'),[label,input]=field('Write a public post','textarea',2000),send=make('button','primary','Publish');send.type='submit';input.required=true;f.append(label,send);root.append(f);let requestId=crypto.randomUUID();
      f.addEventListener('submit',async e=>{e.preventDefault();if(send.disabled)return;send.disabled=true;try{await request('create-post',{method:'POST',body:{body:input.value,requestId}});input.value='';requestId=crypto.randomUUID();el('dialog-status').textContent='Submitted. Publication follows Mobster’s existing moderation rules.';await load();}catch(e){dialogError(e);}finally{send.disabled=false;}});
    }
    const list=make('div','collection-list');root.append(list);
    async function load(cursor){
      const data=await request('posts',{params:{kind,cursor}});if(!dialogActive(generation))return;
      if(!cursor)list.replaceChildren();
      if(!cursor&&!data.items?.length)list.append(make('p','muted','No posts yet.'));
      for(const item of data.items||[]){let n=make('article','comment');n.append(make('strong','',item.displayName||item.username||'Member'),make('p','',item.body||''));if(kind==='mine')n.append(make('p','form-note',[item.publicationState,item.moderationState].filter(Boolean).join(' · ')));if(item.authorId&&item.authorId!==account.id)n.append(button('View profile',()=>showPerson(item.authorId)));if(item.publicationState==='published')communityControls(n,item);list.append(n);}
      if(data.nextCursor){const more=button('More posts',async()=>{await load(data.nextCursor);more.remove()});list.append(more);}
    }
    try{await load();}catch(e){dialogError(e);}
  }
  async function showPerson(id){
    const {root,generation}=dialog('Profile');
    try{const p=await request('public-profile',{params:{id}});if(!dialogActive(generation))return;root.append(profileHeader(p));const rel=make('div','account-actions');rel.append(button('Followers',()=>showRelationships('followers',id)),button('Following',()=>showRelationships('following',id)));root.append(rel);if(id!==account.id){let following=!!p.following;const b=button(following?'Following':'Follow',async()=>{const r=await request('follow',{method:'POST',body:{targetId:id,following:!following}});following=!!r.following;b.textContent=following?'Following':'Follow';});root.append(b);}}catch(e){dialogError(e);}
  }
  function showPeople(){
    const {root,generation}=dialog('Find people');
    const f=make('form','form-stack'),[label,input]=field('Username','search',80),btn=make('button','primary','Search people'),list=make('div','collection-list');btn.type='submit';input.required=true;f.append(label,btn);root.append(f,list);
    f.addEventListener('submit',async e=>{e.preventDefault();if(btn.disabled)return;btn.disabled=true;try{const r=await request('people',{method:'POST',body:{query:input.value.trim()}});if(!dialogActive(generation))return;list.replaceChildren();if(!r.items?.length)list.append(make('p','muted','No accounts found.'));for(const row of r.items||[])list.append(actionRow(row.displayName+' · @'+row.username,()=>showPerson(row.accountId)));}catch(e){dialogError(e);}finally{btn.disabled=false;}});
  }
  async function showNotifications(){
    const {root,generation}=dialog('Notifications');const list=make('div','collection-list');root.append(list);
    async function load(cursor){const r=await request('notifications',{params:{cursor}});if(!dialogActive(generation))return;if(!cursor)list.replaceChildren();if(!r.items?.length&&!cursor)list.append(make('p','muted','No notifications.'));for(const item of r.items||[]){const n=make('div','account-row'),k={follow:'followed you',new_follower:'followed you',post_like:'liked your post',post_comment:'commented on your post',comment_reply:'replied to your comment'};n.append(make('p','',String(item.actorName||'Mobster member')+' '+(k[item.kind]||'sent an activity update')));if(item.id)n.append(button(item.read?'Dismiss':'Mark read',async()=>{await request('notifications',{method:'POST',body:{id:item.id,action:item.read?'dismiss':'read'}});await load();}));list.append(n);}if(r.nextCursor){const b=button('More',async()=>{await load(r.nextCursor);b.remove()});list.append(b);}}
    try{await load();}catch(e){dialogError(e);}
  }
  async function showPlaylists(){
    const {root,generation}=dialog('Music playlists');
    const f=make('form','form-stack compose-area'),[label,input]=field('Playlist name','text',80),create=make('button','primary','Create playlist');input.required=true;create.type='submit';f.append(label,create);const list=make('div','collection-list');root.append(f,list);let id=crypto.randomUUID();
    f.addEventListener('submit',async e=>{e.preventDefault();if(create.disabled)return;create.disabled=true;try{await request('playlists',{method:'POST',body:{action:'create',playlistId:id,name:input.value}});id=crypto.randomUUID();input.value='';await load();}catch(e){dialogError(e);}finally{create.disabled=false;}});
    async function load(){const r=await request('playlists');if(!dialogActive(generation))return;list.replaceChildren();if(!r.items?.length)list.append(make('p','muted','No playlists yet.'));for(const item of r.items||[])list.append(actionRow(item.name,()=>showTracks(item)));}
    try{await load();}catch(e){dialogError(e);}
  }
  async function showTracks(playlist){
    const {root,generation}=dialog(playlist.name);
    const list=make('div','collection-list');root.append(list);let feedSession='';
    async function load(cursor){const r=await request('playlist-tracks',{params:{id:playlist.playlistId,cursor},session:cursor?feedSession:''});if(!dialogActive(generation))return;feedSession=r.feedSessionToken;if(!cursor)list.replaceChildren();if(!r.items?.length&&!cursor)list.append(make('p','muted','No tracks.'));for(const item of r.items||[])list.append(actionRow(item.title||'Track',()=>{el('detail-dialog').close();return play(item,feedSession);}));if(r.nextCursor){const b=button('More tracks',async()=>{await load(r.nextCursor);b.remove()});list.append(b);}}
    try{await load();}catch(e){dialogError(e);}
  }
  function musicControls(node,item,session){
    if(!account.id)return;
    node.append(button('Add to playlist',()=>pickPlaylist(item,session)));
  }
  async function pickPlaylist(item,session){
    const {root,generation}=dialog('Add to playlist');
    try{const r=await request('playlists');if(!dialogActive(generation))return;if(!r.items?.length){root.append(make('p','muted','Create a playlist first.'),button('Create playlist',()=>showPlaylists()));return;}for(const p of r.items||[])root.append(actionRow(p.name,async()=>{await request('playlists',{method:'POST',body:{action:'add',playlistId:p.playlistId,contentId:item.contentId},session});el('dialog-status').textContent='Added to '+p.name;}));}catch(e){dialogError(e);}
  }

  async function showRelationships(kind,id){const title=kind==='blocked'?'Blocked accounts':kind[0].toUpperCase()+kind.slice(1);const {root,generation}=dialog(title);async function load(cursor){const r=await request('relationships',{params:{kind,id,cursor}});if(!dialogActive(generation))return;if(!cursor)root.replaceChildren();if(!cursor&&!r.items?.length)root.append(make('p','muted','No accounts.'));for(const item of r.items||[]){const row=make('div','account-row');const a=kind==='blocked'?make('span','',item.displayName||item.username):actionRow(item.displayName||item.username,()=>showPerson(item.accountId),'person');row.append(a);if(kind==='blocked')row.append(button('Unblock',async()=>{await request('unblock',{method:'POST',body:{targetId:item.accountId}});await load();}));root.append(row);}if(r.nextCursor){const more=button('More',async()=>{await load(r.nextCursor);more.remove();});root.append(more);}}try{await load();}catch(e){dialogError(e);}}
  async function showCollection(op,title){const {root,generation}=dialog(title);async function load(after){const r=await request(op,{params:after?{after}:{}});if(!dialogActive(generation))return;if(!after)root.replaceChildren();const rows=op==='hidden-creators'?(r.keys||[]).map(key=>({key})):r.items||[];if(!rows.length&&!after)root.append(make('p','muted','Nothing here yet.'));for(const item of rows){const n=make('div','account-row');n.append(svg(op==='uploads'?'upload':'person'),make('span','',item.fileName||item.name||item.key||'Untitled'));if(op==='uploads')n.append(make('p','muted',item.publicationState||item.uploadState||''));if(op==='hidden-creators')n.append(button('Restore',async()=>{await request(op,{method:'POST',body:{key:item.key}});await load();}));root.append(n);}if(r.nextCursor){const more=button('More',async()=>{await load(r.nextCursor);more.remove();});root.append(more);}}try{await load();}catch(e){dialogError(e);}}
  function needSignIn(){if(account.id)return false;if(el('detail-dialog').open)el('detail-dialog').close();location.hash='account';return true;}
  function showCreate(){const {root}=dialog('Create','sheet');for(const [label,icon] of [['Video','smart_display'],['Photo','image'],['Audio','music_note'],['Post','edit'],['Go live','live_tv']])root.append(actionRow(label,()=>{if(needSignIn())return;if(label==='Post'){showPosts('mine');return;}const {root:page}=dialog(label==='Go live'?'Live studio':'Add details','page');page.append(make('h2','section-title',label==='Go live'?'Live studio':'Upload '+label.toLowerCase()),make('p','muted','This upload action is not yet available in the web client. Use the Android app.'));},icon));}
  function showSecurity(){const {root}=dialog('Account security','page');root.append(make('h2','section-title','Sign-in methods'),actionRow('Passkeys',()=>{const {root:p}=dialog('Passkeys');p.append(make('p','muted','Your existing Android and web passkeys use the same account. Manage or add passkeys in the Android app.'));},'passkey'),actionRow('Password',()=>{const {root:p}=dialog('Password');p.append(make('p','muted','Manage your password in the Android app.'));},'person'));}
  async function searchPeopleInline(query){const generation=state.generation;try{const r=await request('people',{method:'POST',body:{query}});if(generation!==state.generation)return;const box=el('content');for(const row of r.items||[])box.append(actionRow((row.displayName||row.username)+' · @'+row.username,()=>showPerson(row.accountId),'person'));if(!r.items?.length)message('No accounts found');}catch(e){message(errorText(e));}}
  async function showMusicLibraryInline(root=el('content'),kind='saved',active=()=>state.view==='music'){
    try{const data=await request('music-library',{params:{kind}});if(!active())return;root.replaceChildren();const tabs=make('div','tabs');for(const key of ['saved','liked','recent']){const b=button(key[0].toUpperCase()+key.slice(1),()=>showMusicLibraryInline(root,key,active));b.setAttribute('aria-selected',String(key===kind));tabs.append(b);}root.append(tabs);if(!data.items?.length)root.append(make('p','muted','Nothing here yet.'));for(const item of data.items||[])root.append(nativeFeedCard(item,'music',data.feedSessionToken||''));}catch(e){if(active())root.append(make('p','muted',errorText(e)));}
  }
  function showMusicLibrary(){const {root,generation}=dialog('Saved music');void showMusicLibraryInline(root,'saved',()=>dialogActive(generation));}
  async function showPlaylistsInline(){const g=state.generation;try{const r=await request('playlists');if(state.generation!==g||state.view!=='music')return;const root=el('content');root.append(button('Create playlist',()=>showPlaylists(),'secondary'));if(!r.items?.length)root.append(make('p','muted','No playlists yet.'));for(const item of r.items||[])root.append(actionRow(item.name,()=>showTracks(item),'playlist_play'));}catch(e){message(errorText(e));}}
  function playerOptions(media,item,queue,playQueue,index){const {root}=dialog('Player options','sheet');root.append(actionRow('Playback speed',()=>{const {root:p}=dialog('Playback speed','sheet');for(const speed of [.75,1,1.25,1.5,2])p.append(actionRow(speed+'×',()=>{media.playbackRate=speed;el('detail-dialog').close();},media.playbackRate===speed?'check':'radio_button_unchecked'));},'history'));if(media.tagName==='VIDEO'){root.append(actionRow('Fullscreen',async()=>{el('detail-dialog').close();if(media.requestFullscreen)await media.requestFullscreen();},'smart_display'),actionRow('Subtitle track',()=>{const {root:p}=dialog('Subtitle track','sheet');const tracks=Array.from(media.textTracks);p.append(actionRow('Off',()=>{tracks.forEach(t=>t.mode='disabled');el('detail-dialog').close();},'close'));for(const t of tracks)p.append(actionRow(t.label||t.language||'Subtitle',()=>{tracks.forEach(x=>x.mode=x===t?'showing':'disabled');el('detail-dialog').close();},'check'));if(!tracks.length)p.append(make('p','muted','No subtitle tracks supplied.'));},'chat_bubble'));}if(item.mediaType==='audio'){root.append(actionRow('Playing next',()=>{const {root:p}=dialog('Playing next','sheet');for(let i=0;i<queue.length;i++)p.append(actionRow(queue[i].item.title||'Track',()=>{el('detail-dialog').close();playQueue(i-index);},'music_note'));if(!queue.length)p.append(make('p','muted','No queue available.'));},'playlist_play'));}root.append(actionRow('Track details',()=>{const {root:p}=dialog('Track details','sheet');p.append(make('h2','section-title',item.title||'Media'),make('p','muted',item.creatorName||''));},'music_note'));}
  return {account,bootstrap,renderAccount,renderLibrary,recordSearch,externalControls,communityControls,musicControls,nativeSave,recordPlayback,request,setIdentity,showNotifications,showCreate,showMusicLibraryInline,showPlaylistsInline,searchPeopleInline,playerOptions};
}
