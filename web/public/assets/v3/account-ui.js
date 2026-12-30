import {safeUrl} from '../core.js';
import {passkeySupported,signInWithPasskey} from './passkey-web.js';
export function createAccountUI({state,el,make,svg,message,storage,submitSearch,switchView,closePlayer,play,thumbnail,nativeFeedCard}){
  const account={id:null,ready:false,generation:0};
  let dialogGeneration=0;let libraryGeneration=0;
  function errorText(e){
    const code=String(e?.message||'');
    if(code==='sign_in_required'||code==='session_expired'||code==='account_changed')return 'Your session changed. Please sign in again.';
    if(code==='invalid_credentials'||code==='invalid_login'||code==='authentication_failed')return 'Username or password was not accepted.';
    if(code==='invalid_factor')return 'Incorrect authenticator code. Try again.';
    if(code==='factor_expired'||code==='factor_restart_required')return 'Authenticator verification expired. Sign in again.';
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
    account.id=typeof id==='string'?id:null;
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
  function actionRow(label,fn){const b=button(label,fn,'account-link');b.append(svg('arrow'));return b;}
  function section(title){const s=make('section');s.append(make('h2','section-title',title));return s;}
  function formMsg(form){const n=make('p','form-note');n.setAttribute('role','status');form.append(n);return n;}
  function page(){el('content').replaceChildren();el('content').className='account-page';return el('content');}
  function loginForm(parent){
    const f=make('form','form-stack'),[u,username]=field('Username','text',64),[p,password]=field('Password','password',256);
    username.required=true;username.autocomplete='username';password.required=true;password.autocomplete='current-password';
    const submit=make('button','primary','Sign in');submit.type='submit';f.append(u,p,submit);
    const status=formMsg(f);
    const factorForm=make('form','form-stack'),[factorLabel,factorCode]=field('Authenticator code','text',6);
    factorCode.required=true;factorCode.inputMode='numeric';factorCode.pattern='[0-9]{6}';factorCode.autocomplete='one-time-code';
    const factorSubmit=make('button','primary','Verify');factorSubmit.type='submit';
    const cancelFactor=make('button','quiet','Cancel');cancelFactor.type='button';
    const recoveryButton=make('button','quiet','Use recovery code');recoveryButton.type='button';
    const factorInstructions=make('p','form-note','Enter the six-digit code from your authenticator app.');
    factorForm.append(factorInstructions,factorLabel,factorSubmit,recoveryButton,cancelFactor);
    const factorStatus=formMsg(factorForm);
    let pendingFactor=false,passkeyButton=null,factorStage='login';
    factorForm.hidden=true;
    function showPrimary(){
      pendingFactor=false;factorForm.hidden=true;f.hidden=false;factorStage='login';
      factorCode.value='';factorStatus.textContent='';factorInstructions.textContent='Enter the six-digit code from your authenticator app.';
      factorCode.type='text';factorCode.maxLength=6;factorCode.inputMode='numeric';factorCode.pattern='[0-9]{6}';recoveryButton.hidden=false;
      if(passkeyButton)passkeyButton.hidden=false;
    }
    function finishPrimary(r){
      if(r.mfaRequired===true){pendingFactor=true;f.hidden=true;factorForm.hidden=false;if(passkeyButton)passkeyButton.hidden=true;
        factorCode.value='';factorStatus.textContent='';factorCode.focus();return;}
      if(r.signedIn!==true||typeof r.accountId!=='string')throw Error('invalid_session_response');
      setIdentity(r.accountId);closePlayer();switchView('account');
    }
    factorForm.addEventListener('submit',async e=>{
      e.preventDefault();if(!pendingFactor||factorSubmit.disabled)return;
      const code=factorCode.value.toLowerCase(),pattern=factorStage==='recovery'?/^[0-9a-f]{32}$/:/^\d{6}$/;
      if(!pattern.test(code))return;
      factorCode.value='';factorSubmit.disabled=true;cancelFactor.disabled=true;recoveryButton.disabled=true;
      try{
        const op=factorStage==='recovery'?'totp-recovery-verify':factorStage==='reset'?'totp-reset-confirm':'totp-verify';
        const r=await request(op,{method:'POST',body:{code},accountRequired:false});
        if(factorStage==='recovery'){
          if(r.resetRequired!==true)throw Error('factor_restart_required');
          const setup=await request('totp-reset-options',{method:'POST',body:{},accountRequired:false});
          const uri=new URL(setup.setupUri),key=uri.searchParams.get('secret');
          if(uri.protocol!=='otpauth:'||uri.hostname!=='totp'||uri.searchParams.get('issuer')!=='Mobster'||
             uri.searchParams.get('digits')!=='6'||uri.searchParams.get('period')!=='30'||uri.searchParams.get('algorithm')!=='SHA1'||!key||!/[A-Z2-7]{32}/.test(key)||key.length!==32)throw Error('factor_restart_required');
          factorStage='reset';factorCode.type='text';factorCode.maxLength=6;factorCode.inputMode='numeric';factorCode.pattern='[0-9]{6}';
          factorInstructions.textContent='Enter this time-based setup key in Google Authenticator, then enter its new six-digit code: '+key;
          factorStatus.textContent='';factorCode.focus();
        }else if(factorStage==='reset'){
          if(r.signInRequired!==true||!Array.isArray(r.recoveryCodes)||r.recoveryCodes.length!==10||
            !r.recoveryCodes.every(c=>typeof c==='string'&&/^[0-9a-f]{32}$/.test(c)))throw Error('factor_restart_required');
          showPrimary();
          const codes=make('pre','form-note',r.recoveryCodes.join('\n'));
          const panel=make('section','form-stack');panel.append(make('h2','section-title','Save your new recovery codes'),
            make('p','form-note','Keep these somewhere safe. Each code works once.'),codes);
          const done=button('Done',async()=>{codes.textContent='';panel.remove();status.textContent='Authenticator reset. Sign in again.';});
          panel.append(done);parent.append(panel);
        }else finishPrimary(r);
      }catch(err){if(err.message==='invalid_factor'){factorStatus.textContent=errorText(err);factorCode.focus();}
        else{showPrimary();status.textContent='Authenticator verification ended. Sign in again.';}}
      finally{factorSubmit.disabled=false;cancelFactor.disabled=false;recoveryButton.disabled=false;}
    });
    recoveryButton.addEventListener('click',async()=>{if(!pendingFactor||factorSubmit.disabled||factorStage!=='login')return;
      recoveryButton.disabled=true;factorSubmit.disabled=true;cancelFactor.disabled=true;
      try{const r=await request('totp-recovery-options',{method:'POST',body:{},accountRequired:false});if(r.recoveryRequired!==true)throw Error('factor_restart_required');
        factorStage='recovery';recoveryButton.hidden=true;factorCode.type='password';factorCode.maxLength=32;factorCode.inputMode='text';factorCode.pattern='[0-9A-Fa-f]{32}';
        factorInstructions.textContent='Enter an unused recovery code. A new authenticator setup is required.';factorCode.value='';factorCode.focus();
      }catch{showPrimary();status.textContent='Recovery could not start. Sign in again.';}
      finally{recoveryButton.disabled=false;factorSubmit.disabled=false;cancelFactor.disabled=false;}
    });
    cancelFactor.addEventListener('click',async()=>{if(factorSubmit.disabled)return;
      try{await request('totp-cancel',{method:'POST',body:{},accountRequired:false});}catch{}
      showPrimary();status.textContent='Sign-in cancelled.';
    });
    f.addEventListener('submit',async e=>{
      e.preventDefault();if(submit.disabled)return;submit.disabled=true;status.textContent='Signing in…';
      try{const r=await request('login',{method:'POST',body:{username:username.value.trim(),password:password.value},accountRequired:false});password.value='';finishPrimary(r);}
      catch(err){password.value='';status.textContent=errorText(err);}finally{submit.disabled=false;}
    });
    const note=make('p','form-note','Existing password sign-in is available. Passkey-only web sign-in requires browser and server related-origin support. Your Android account is unchanged.');
    parent.append(make('h2','section-title','Sign in to your Mobster account'),f,factorForm,note);
    const generation=state.generation;
    void (async()=>{
      try{
        if(!await passkeySupported())return;
        const capability=await request('passkey-status',{accountRequired:false});
        if(!capability.available||state.generation!==generation||account.id)return;
        const passkey=button('Sign in with passkey',async()=>{
          try{const r=await signInWithPasskey(request);finishPrimary(r);}
          catch(e){status.textContent=e.name==='NotAllowedError'?'Passkey sign-in cancelled or unavailable. Try again.':errorText(e);}
        },'primary');
        passkeyButton=passkey;passkey.hidden=pendingFactor;parent.insertBefore(passkey,f);note.textContent='Use your existing Mobster passkey or password. New account creation requires verified mobile signup.';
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
    const status=formMsg(f);f.addEventListener('submit',async e=>{e.preventDefault();if(save.disabled)return;save.disabled=true;try{await request('profile',{method:'PATCH',body:{displayName:display.value,bio:bio.value}});status.textContent='Profile saved.';await renderAccount();}catch(err){status.textContent=errorText(err);}finally{save.disabled=false;}});
    parent.append(f);
  }
  async function renderAccount(){
    const generation=state.generation;const parent=page();
    el('refresh').hidden=true;message('');
    if(!account.id){el('subtitle').textContent='Your account, library and activity.';loginForm(parent);return;}
    el('subtitle').textContent='Manage your Mobster account.';
    try{
      const profile=await request('profile');if(state.generation!==generation||state.view!=='account')return;
      if(profile.accountId!==account.id)throw Error('account_changed');
      parent.append(profileHeader(profile));
      const counts=make('div','profile-counts');
      for(const [label,key]of [['Followers','followerCount'],['Following','followingCount'],['Published','publishedCount']]){
        if(Number.isInteger(profile[key])){const n=make('span','');n.append(make('strong','',profile[key]),document.createTextNode(' '+label));counts.append(n);}
      }parent.append(counts);
      const edit=section('Profile');editProfile(profile,edit);parent.append(edit);
      const activities=section('Your activity');
      activities.append(actionRow('Your library',()=>location.hash='history'),actionRow('Music playlists',()=>showPlaylists()),actionRow('My posts',()=>showPosts('mine')),actionRow('Community posts',()=>showPosts('all')),actionRow('Find people',()=>showPeople()),actionRow('Notifications',()=>showNotifications()));parent.append(activities);
      parent.append(button('Sign out',async()=>{const r=await request('logout',{method:'POST',body:{}});setIdentity(null);closePlayer();switchView('account');if(!r.revoked)message('Signed out of this browser','The server did not confirm revocation.');}));
    }catch(e){if(state.generation===generation)message('Couldn’t load account',errorText(e),true);}
  }
  function dialog(title){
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
    const n=make('div','account-row'),url=safeUrl(row.url),title=row.title||'Video';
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
    const {root,generation}=dialog('Comments');
    const list=make('div','collection-list'),f=make('form','form-stack'),[label,input]=field('Write a comment','textarea',2000),send=make('button','primary','Post comment');send.type='submit';input.required=true;f.append(label,send);root.append(f,list);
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
    try{const p=await request('public-profile',{params:{id}});if(!dialogActive(generation))return;root.append(profileHeader(p));if(id!==account.id){let following=!!p.following;const b=button(following?'Following':'Follow',async()=>{const r=await request('follow',{method:'POST',body:{targetId:id,following:!following}});following=!!r.following;b.textContent=following?'Following':'Follow';});root.append(b);}}catch(e){dialogError(e);}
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
  return {account,bootstrap,renderAccount,renderLibrary,recordSearch,externalControls,communityControls,musicControls,nativeSave,recordPlayback,request,setIdentity};
}
