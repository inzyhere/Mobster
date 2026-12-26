import {safeUrl, historyRows, addHistory, searchRows, durationLabel, feedIdentity} from '../core.js';
import {createAccountUI} from './account-ui.js';
const el = id => document.getElementById(id);
const state = {view: '', query: '', lastSearch: '', cursor: null, page: 0, session: '', seen: new Set(), generation: 0, controller: null, busy: false, discovery: null, playerGeneration: 0, musicQueue: [], activeQueue: [], queueIndex: -1};
const views = {
  home: ['DISCOVER', 'Home', 'Videos and posts from Mobster.'],
  shorts: ['DISCOVER', 'Shorts', 'Short videos from the public catalogue.'],
  music: ['LISTEN', 'Music', 'Music from the Mobster catalogue.'],
  history: ['YOUR ACTIVITY', 'Library', 'Recent searches and saved media.'],
  account: ['YOUR ACCOUNT', 'Me', 'Manage your Mobster account.'],
  search: ['DISCOVER', 'Search', 'Relevant video results from Mobster’s search engine.'],
  settings: ['', 'Settings', ''],
  about: ['', 'About Mobster', '']
};
const storage = {
  get(k, fallback) { try { return JSON.parse(localStorage.getItem(k)) ?? fallback; } catch { return fallback; } },
  set(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch {} }
};
const svg = name => {
  const s = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  s.setAttribute('class', 'icon'); s.setAttribute('aria-hidden','true');
  const u = document.createElementNS('http://www.w3.org/2000/svg', 'use'); u.setAttribute('href', '#i-' + name); s.append(u); return s;
};
function make(tag, cls, text) {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (text != null) n.textContent = String(text);
  return n;
}
function message(title, detail = '', empty = false) {
  el('status').replaceChildren();
  el('status').className = empty ? 'status empty' : 'status';
  if (title) el('status').append(make('strong', '', title));
  if (detail) el('status').append(make('span', '', detail));
  if(title&&(/discovering|Couldn’t load|unavailable/i.test(title))){const retry=make('button','quiet','Try again');retry.type='button';retry.addEventListener('click',()=>load({refresh:true}));el('status').append(retry);}
}
function setTheme(value) {
  if (value === 'dark' || value === 'light') document.documentElement.dataset.theme = value;
  else delete document.documentElement.dataset.theme;
  const current = value === 'dark' || value === 'light' ? value : 'system';
  storage.set('mobster.theme', current);
  el('theme').setAttribute('aria-label', 'Change color theme (current: ' + current + ')');
  el('theme').title = 'Theme: ' + current;
}
setTheme(storage.get('mobster.theme', 'system'));
el('theme').addEventListener('click', () => {
  const current = document.documentElement.dataset.theme || 'system';
  setTheme(current === 'system' ? 'light' : current === 'light' ? 'dark' : 'system');
});
async function api(operation, params = {}, {session = '', signal} = {}) {
  const url = new URL('/api.php', location.origin);
  url.searchParams.set('operation', operation);
  for (const [key,value] of Object.entries(params)) if (value != null && value !== '') url.searchParams.set(key, String(value));
  const headers = {Accept:'application/json'};
  if(accountUI.account.id)headers['X-Mobster-Account']=accountUI.account.id;
  if (session) headers['X-Feed-Session'] = session;
  const response = await fetch(url, {headers, signal, cache:'no-store', credentials:'same-origin', referrerPolicy:'no-referrer'});
  const json = await response.json().catch(() => null);
  if (!response.ok || !json || Array.isArray(json)) {
    if(accountUI.account.id&&['session_expired','account_changed','sign_in_required'].includes(json?.code)){accountUI.setIdentity(null);closePlayer();switchView('account');}
    throw Error(json?.code || 'api_unavailable');
  }
  return json;
}
function thumbnail(url, icon, duration = '') {
  const thumb = make('div', 'media-thumb'); thumb.append(svg(icon));
  const src = safeUrl(url, {media:true});
  if (src) {
    const img = make('img'); img.alt = ''; img.loading = 'lazy'; img.decoding = 'async'; img.referrerPolicy = 'no-referrer';
    img.addEventListener('error', () => img.remove(), {once:true}); img.src = src; thumb.append(img);
  }
  if (duration) thumb.append(make('span','duration',duration));
  return thumb;
}
function detail(title, subtitle) {
  const div=make('div'); div.append(make('h2','',title || 'Untitled')); if(subtitle)div.append(make('p','meta',subtitle)); return div;
}
function publisherMeta(item,title,meta){const row=make('div','item-metadata'),avatar=make('div','creator-avatar'),src=safeUrl(item.creatorAvatarUrl,{media:true}); if(src){const img=make('img');img.src=src;img.alt='';img.referrerPolicy='no-referrer';img.addEventListener('error',()=>img.replaceWith(svg('person')),{once:true});avatar.append(img);}else avatar.append(svg('person'));row.append(avatar,detail(title,meta));return row;}
function openExternal(result) {
  const url=safeUrl(result.url); if (!url)return null;
  const a=make('a','card-action'); a.href=url; a.target='_blank'; a.rel='noopener noreferrer';
  a.append(thumbnail(result.thumbnail_url,'video', typeof result.duration === 'string' && /^\d{1,2}:\d\d(?::\d\d)?$/.test(result.duration) ? result.duration : ''));
  a.append(detail(result.title || 'Video', result.domain || new URL(url).hostname));
  const hint=make('p','meta','Open original publisher ↗'); a.append(hint); return a;
}
function feedCard(item, view, session) {
  const isMusic = view === 'music' && item.mediaType === 'audio';
  const title = typeof item.title === 'string' && item.title.trim() ? item.title : item.mediaType === 'text' ? 'Post' : 'Untitled';
  const meta = [item.creatorName, durationLabel(item.durationMs)].filter(Boolean).join(' · ');
  const row = make('article',isMusic ? 'music-row' : 'media-card');
  const url = safeUrl(item.mediaUrl,{media:true});
  if (item.mediaType === 'text') {
    row.classList.add('text-card'); row.append(publisherMeta(item,title,meta));
    row.append(make('div','post-body',item.body || '')); accountUI.communityControls(row,item);return row;
  }
  if (isMusic) {
    row.append(thumbnail(item.thumbnailUrl,'music')); const button = make('button','card-action');
    button.type='button'; button.append(detail(title,meta)); button.setAttribute('aria-label','Play '+title);
    button.addEventListener('click',()=>{state.activeQueue=state.musicQueue.slice();state.queueIndex=state.activeQueue.findIndex(x=>x.item.contentId===item.contentId);return play(item,session,true);}); row.append(button,svg('play'));accountUI.musicControls(row,item,session);return row;
  }
  const thumb=thumbnail(item.thumbnailUrl||(item.mediaType==='image'?item.mediaUrl:null),item.mediaType==='image'?'image':'video',durationLabel(item.durationMs));
  if (item.mediaType === 'image') {
    row.classList.add('image-post');row.append(publisherMeta(item,title,meta),thumb);
    if(item.body)row.append(make('div','post-body',item.body)); accountUI.communityControls(row,item);return row;
  }
  if (url && (item.mediaType === 'video' || item.mediaType === 'audio') && item.playbackPolicy !== 'unavailable') {
    const button=make('button','card-action'); button.type='button'; button.setAttribute('aria-label','Play '+title);
    button.append(thumb,publisherMeta(item,title,meta)); button.addEventListener('click',()=>play(item,session));row.append(button);
  } else {
    row.append(thumb,publisherMeta(item,title,[meta,'Playback unavailable'].filter(Boolean).join(' · ')));
  }
  if(item.body)row.append(make('p','post-body',item.body));
  accountUI.communityControls(row,item);accountUI.nativeSave(row,item);return row;
}
function closePlayer(preserveQueue=false) {
  state.playerGeneration++;
  const old=el('media-slot').querySelector('video,audio');
  if(old){old.pause();old.removeAttribute('src');old.load();}
  el('media-slot').replaceChildren();el('player').hidden=true;delete el('player').dataset.collapsed;el('music-transport').hidden=true;el('mini-toggle').hidden=true;el('player-art').replaceChildren();el('player-actions').replaceChildren();el('player-extra').replaceChildren();el('player-status').textContent='';el('queue-controls').hidden=true;
  if(!preserveQueue){state.activeQueue=[];state.queueIndex=-1;}
}
el('close-player').addEventListener('click',()=>closePlayer());
el('collapse-player').addEventListener('click',()=>{const p=el('player');p.dataset.collapsed=p.dataset.collapsed==='true'?'false':'true';el('collapse-player').setAttribute('aria-label',p.dataset.collapsed==='true'?'Expand player':'Minimize player');el('mini-toggle').hidden=p.dataset.collapsed!=='true';});
function playQueue(delta){const next=state.queueIndex+delta;if(next<0||next>=state.activeQueue.length)return;state.queueIndex=next;const entry=state.activeQueue[next];void play(entry.item,entry.session,true);}
el('previous-track').addEventListener('click',()=>playQueue(-1));
el('next-track').addEventListener('click',()=>playQueue(1));el('music-previous').addEventListener('click',()=>playQueue(-1));el('music-next').addEventListener('click',()=>playQueue(1));function currentMedia(){return el('media-slot').querySelector('video,audio');}function togglePlayback(){let m=currentMedia();if(m)m.paused?m.play().catch(()=>{}):m.pause();}el('music-toggle').addEventListener('click',togglePlayback);el('mini-toggle').addEventListener('click',togglePlayback);el('music-progress').addEventListener('input',()=>{const m=currentMedia();if(m&&Number.isFinite(m.duration))m.currentTime=Number(el('music-progress').value);});
async function play(item,session,preserveQueue=false) {
  closePlayer(preserveQueue); const generation=state.playerGeneration;
  el('player-title').textContent=item.title || 'Now playing';el('player-meta').textContent=item.creatorName || '';
  el('player').dataset.kind=item.mediaType;el('player').dataset.collapsed='false';el('collapse-player').setAttribute('aria-label','Minimize player');el('player-art').append(thumbnail(item.thumbnailUrl,'music'));el('player').hidden=false;el('player-status').textContent='Preparing playback…';
  try {
    let url=safeUrl(item.mediaUrl,{media:true});
    if(item.mediaType==='audio' && !url){
      const data=await api('music-playback',{id:item.contentId},{session});
      url=safeUrl(data.mediaUrl,{media:true});
    }
    if(generation!==state.playerGeneration)return;
    if(!url)throw Error('playback_unavailable');
    const media=make(item.mediaType==='audio'?'audio':'video');media.controls=true;media.preload='none';
    media.setAttribute('playsinline','');media.src=url;
    media.addEventListener('error',()=>{if(generation===state.playerGeneration)el('player-status').textContent='Playback unavailable. Try again from the item.'});
    media.addEventListener('playing',()=>{if(generation===state.playerGeneration)void accountUI.recordPlayback(item);},{once:true});
    el('media-slot').append(media);el('player-status').textContent='';
    const updateIcon=()=>{for(const id of ['music-toggle','mini-toggle']){const b=el(id);b.replaceChildren(svg(media.paused?'play_arrow':'pause'));b.setAttribute('aria-label',media.paused?'Play':'Pause');}};media.addEventListener('play',updateIcon);media.addEventListener('pause',updateIcon);updateIcon();if(item.mediaType==='audio'){el('music-transport').hidden=false;media.controls=false;const progress=()=>{const duration=Number.isFinite(media.duration)?media.duration:0;el('music-progress').max=duration||1;el('music-progress').value=media.currentTime||0;el('elapsed').textContent=durationLabel(Math.round(media.currentTime*1000))||'0:00';el('total').textContent=durationLabel(Math.round(duration*1000))||'0:00';};media.addEventListener('loadedmetadata',progress);media.addEventListener('timeupdate',progress);progress();el('music-previous').disabled=!preserveQueue||state.queueIndex<=0;el('music-next').disabled=!preserveQueue||state.queueIndex<0||state.queueIndex>=state.activeQueue.length-1;}
    accountUI.communityControls(el('player-actions'),item);accountUI.nativeSave(el('player-actions'),item);
    const toggle=make('button','quiet','Pause');toggle.type='button';toggle.addEventListener('click',()=>media.paused?media.play().catch(()=>{}):media.pause());media.addEventListener('play',()=>toggle.textContent='Pause');media.addEventListener('pause',()=>toggle.textContent='Play');if(item.mediaType!=='audio')el('player-actions').append(toggle);
    const opts=make('button','quiet','Player options');opts.type='button';opts.addEventListener('click',()=>accountUI.playerOptions(media,item,state.activeQueue.slice(),playQueue,state.queueIndex));el('player-actions').append(opts);
    if(preserveQueue&&item.mediaType==='audio'&&state.activeQueue.length){el('queue-controls').hidden=true;el('previous-track').disabled=state.queueIndex<=0;el('next-track').disabled=state.queueIndex>=state.activeQueue.length-1;media.addEventListener('ended',()=>{if(generation===state.playerGeneration)playQueue(1);},{once:true});}
    // A click initiates this only; browser may require another deliberate Play tap.
    try{await media.play();}catch{if(generation===state.playerGeneration)el('player-status').textContent='Press play to start.';}
  }catch{if(generation===state.playerGeneration)el('player-status').textContent='Playback unavailable. Try again from the item.';}
}
let previousView='home',searchKind='all',musicKind='discover',topicId='',topics=[];
function topicTabs(){tabBar([['','For You'],...topics.map(t=>[t.topicId,t.label])],topicId,id=>{topicId=id;state.controller?.abort();state.generation++;state.busy=false;state.cursor=null;state.page=0;state.session='';state.seen.clear();el('content').replaceChildren();topicTabs();void load();});}
async function loadTopics(){const g=state.generation;topicTabs();try{const data=await api('topics');if(state.generation!==g||state.view!=='home')return;topics=(Array.isArray(data.items)?data.items:[]).filter(t=>typeof t.label==='string'&&/^[0-9a-f-]{36}$/i.test(t.topicId)).slice(0,25);topicTabs();}catch{}}
function tabBar(options,selected,activate){const bar=el('view-tabs');bar.replaceChildren();bar.hidden=false;for(const [key,title] of options){const b=make('button','',title);b.type='button';b.setAttribute('aria-selected',String(selected===key));b.addEventListener('click',()=>activate(key));bar.append(b);}}
async function recentSearches(){
  const generation=state.generation;const box=el('content');box.className='content list';el('view-tabs').hidden=true;
  try{const queries=accountUI.account.id?(await accountUI.request('search-history')).queries:historyRows(storage.get('mobster.searchHistory',[])).map(x=>typeof x==='string'?x:x.query);if(generation!==state.generation)return;
    box.append(make('h2','section-title','Recent searches'));for(const q of queries||[]){const row=make('div','history-row'),b=make('button','',q);b.type='button';b.addEventListener('click',()=>submitSearch(q));row.append(svg('history'),b);box.append(row);}if(!queries?.length)box.append(make('p','muted','No recent searches.'));
  }catch{message('Couldn’t load recent searches','Search is still available.');}
}
function settings(){el('content').className='account-page';const b=el('content');b.append(make('h2','section-title','Appearance'));const tabs=make('div','tabs');for(const t of ['system','light','dark']){const n=make('button','',t[0].toUpperCase()+t.slice(1));n.type='button';n.setAttribute('aria-selected',String((document.documentElement.dataset.theme||'system')===t));n.addEventListener('click',()=>{setTheme(t);for(const item of tabs.children)item.setAttribute('aria-selected',String(item===n));});tabs.append(n);}b.append(tabs);const link=make('a','account-link','About Mobster');link.href='#about';link.append(svg('arrow'));b.append(link);}
function about(){const b=el('content');b.className='account-page';b.append(make('h2','account-stat','Mobster'),make('p','muted','Open-source media discovery.'));const a=make('a','account-link','Project information and licenses');a.href='https://github.com/inzyhere/Mobster';a.rel='noopener noreferrer';a.target='_blank';b.append(a);}
function searchTabs(){tabBar([['all','All'],['video','Videos + playlists'],['shorts','Shorts'],['live','Live'],['people','People']],searchKind,k=>{searchKind=k;state.controller?.abort();state.generation++;state.busy=false;el('more').hidden=true;searchTabs();el('content').replaceChildren();message('');if(k==='people'){if(!accountUI.account.id){message('Sign in to find people','Open Me to continue.',true);return;}void accountUI.searchPeopleInline(state.query);return;}if(k==='shorts'||k==='live'){message('Not available in web search yet','The current video search service does not expose '+(k==='shorts'?'shorts':'live')+' filtering.',true);return;}state.cursor=null;state.page=0;state.seen.clear();void load();});}
function musicTabs(){tabBar([['discover','Discover'],['library','Library'],['playlists','Playlists']],musicKind,k=>{musicKind=k;state.controller?.abort();state.generation++;state.busy=false;el('more').hidden=true;musicTabs();el('content').replaceChildren();message('');if(k==='discover'){state.cursor=null;state.page=0;state.seen.clear();void load();}else if(!accountUI.account.id){message('Sign in to your music '+k,'Open Me to continue.',true);}else if(k==='library')void accountUI.showMusicLibraryInline();else void accountUI.showPlaylistsInline();});}
function renderHeading(){
  const [eye,title,subtitle]=views[state.view];
  el('eyebrow').textContent=eye;el('heading').textContent=state.view==='search'?'Search results':title;
  el('subtitle').textContent=state.view==='search'||(state.view==='music'&&state.query)?state.query:subtitle;
  document.body.dataset.view=state.view;const focused=['search','history','settings','about'].includes(state.view);el('back').hidden=!focused&&!(state.view==='account'&&!accountUI.account.id);el('top-title').hidden=!focused||state.view==='search';el('top-title').textContent=title;document.querySelector('.brand').hidden=focused;el('open-search').hidden=state.view!=='home';el('notifications').hidden=focused||state.view==='music';el('theme').hidden=state.view!=='account';el('search-form').hidden=!['search','music'].includes(state.view);el('view-tabs').hidden=true;
  el('query').placeholder=state.view==='music'?'Search music':'Search Mobster';el('query').setAttribute('aria-label',el('query').placeholder);
  for(const link of document.querySelectorAll('[data-view]')){
    if(link.dataset.view===state.view)link.setAttribute('aria-current','page');else link.removeAttribute('aria-current');
  }
  el('content').className='content'+(['music','history'].includes(state.view)?' list':'');
  el('refresh').hidden=false;el('refresh').textContent='Refresh';el('refresh').disabled=false;
  el('more').hidden=true;el('more').disabled=false;
}
function switchView(view,query=''){
  if(!views[view])view='home';
  if(view!==state.view&&state.view)previousView=state.view;
  state.controller?.abort();state.generation++;state.view=view;state.query=query;
  state.cursor=null;state.page=0;state.session='';state.seen=new Set();state.discovery=null;state.busy=false;
  el('content').replaceChildren();el('content').setAttribute('aria-busy','false');renderHeading();message('');
  if(view==='history')void accountUI.renderLibrary();else if(view==='account')void accountUI.renderAccount();else if(view==='settings')settings();else if(view==='about')about();else if(view==='search'){searchKind='all';if(query){searchTabs();void load();}else void recentSearches();}else if(view==='music'){musicKind='discover';musicTabs();void load();}else if(view==='home'){topicId='';void loadTopics();void load();}else void load();
}
async function load({append=false,refresh=false}={}){
  if(state.busy||['account','history','settings','about'].includes(state.view)||(state.view==='music'&&musicKind!=='discover')||(state.view==='search'&&!['all','video'].includes(searchKind)))return;
  const generation=state.generation;const view=state.view;const query=state.query;
  state.controller=new AbortController();state.busy=true;
  const signal=state.controller.signal;el('content').setAttribute('aria-busy','true');el('more').disabled=true;el('refresh').disabled=true;
  message('',append?'Loading more…':'Loading…');
  try{
    let data,rows,hasMore=false,cursor=null,discovery=null;
    if(view==='search'){
      data=await api('search',{q:query,page:append?state.page+1:0,cursor:append?state.cursor:null,refresh:refresh&&!append?'1':null},{signal});
      rows=searchRows(data);cursor=typeof data.next_cursor==='string'?data.next_cursor:null;
      hasMore=data.has_more===true;discovery=typeof data.discovery==='string'?data.discovery:null;
    }else{
      data=await api('feed',{surface:view==='home'&&topicId?'topic':view,topicId:view==='home'?topicId:null,q:view==='music'?query:null,cursor:append?state.cursor:null},{session:append?state.session:'',signal});
      if(!Array.isArray(data.items)||typeof data.feedSessionToken!=='string')throw Error('invalid_response');
      rows=data.items;cursor=typeof data.nextCursor==='string'?data.nextCursor:null;hasMore=Boolean(cursor);
    }
    if(signal.aborted||generation!==state.generation)return;
    if(!append){el('content').replaceChildren();state.seen.clear();state.page=0;if(view==='music')state.musicQueue=[];}else state.page++;
    state.cursor=cursor;state.discovery=discovery;if(view!=='search')state.session=data.feedSessionToken;
    for(const row of rows){
      const id=view==='search'?safeUrl(row.url):feedIdentity(row);
      if(!id||state.seen.has(id))continue;
      if(view==='music'&&row.mediaType==='audio')state.musicQueue.push({item:row,session:state.session});
      const card=view==='search'?openExternal(row):feedCard(row,view,state.session);
      if(!card)continue;
      state.seen.add(id);if(view==='search'){const article=make('article','media-card');article.append(card);accountUI.externalControls(article,row);el('content').append(article);}else el('content').append(card);
    }
    el('more').hidden=!hasMore || (view==='search'&&state.page>=100);
    if(!state.seen.size){
      if(view==='search'&&['discovering','partial'].includes(state.discovery))message('Still discovering videos','Refresh to check for newly indexed results.',true);
      else if(view==='search'&&state.discovery==='unavailable')message('Search temporarily unavailable','Try again later.',true);
      else message(view==='search'?'No videos found':'Nothing here yet',hasMore?'More results may be available.':'Try again or explore another section.',true);
    }else if(view==='search'&&['discovering','partial'].includes(state.discovery))message('','Results are still being discovered. Refresh to check for more.');
    else message('');
  }catch(e){
    if(signal.aborted||generation!==state.generation)return;
    message('Couldn’t load '+(view==='search'?'search results':view),'Check your connection and try again.',!state.seen.size);
  }finally{
    if(generation===state.generation){
      state.busy=false;el('content').setAttribute('aria-busy','false');el('more').disabled=false;el('refresh').disabled=false;
    }
  }
}
function submitSearch(raw,record=true){
  const q=raw.trim();if(!q)return;
  if(record&&!accountUI.account.id)storage.set('mobster.searchHistory',addHistory(storage.get('mobster.searchHistory',[]),q));
  el('query').value=q;state.lastSearch=q;
  if(location.hash!=='#search')window.history.pushState(null,'','#search');
  switchView('search',q);if(record&&accountUI.account.id)void accountUI.recordSearch(q);
}
function navigate(){
  const requested=location.hash.slice(1)||'home';
  if(requested==='search'){switchView('search',state.lastSearch);return;}
  switchView(requested);
}
el('open-search').addEventListener('click',()=>{state.lastSearch='';el('query').value='';location.hash='search';if(state.view==='search')switchView('search','');setTimeout(()=>el('query').focus(),0);});
el('back').addEventListener('click',()=>{if(state.view==='account'&&!accountUI.account.id){if(document.body.dataset.authStep==='password'){void accountUI.renderAccount();return;}location.hash='home';return;}location.hash=state.view==='history'||state.view==='settings'?'account':state.view==='about'?'settings':previousView==='search'?'home':previousView;});
el('notifications').addEventListener('click',()=>accountUI.account.id?accountUI.showNotifications():location.hash='account');
el('create').addEventListener('click',()=>accountUI.showCreate());
el('search-form').addEventListener('submit',e=>{e.preventDefault();if(state.view==='music'){const q=el('query').value.trim();if(q.length>=2)switchView('music',q);return;}submitSearch(el('query').value);});
window.addEventListener('hashchange',navigate);
el('refresh').addEventListener('click',()=>{
  if(['history','account'].includes(state.view))return;
  if(state.view==='search'){void load({refresh: ['discovering','partial'].includes(state.discovery)});return;}
  void load();
});
el('more').addEventListener('click',()=>void load({append:true}));
const accountUI=createAccountUI({state,el,make,svg,message,storage,submitSearch,switchView,closePlayer,play,thumbnail,nativeFeedCard:feedCard});
const moreObserver=new IntersectionObserver(entries=>{if(entries.some(e=>e.isIntersecting)&&!el('more').hidden&&state.view==='shorts')void load({append:true});});moreObserver.observe(el('more'));
await accountUI.bootstrap();
navigate();
