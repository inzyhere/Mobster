import {safeUrl, historyRows, addHistory, searchRows, durationLabel, feedIdentity} from './core.js';
const el = id => document.getElementById(id);
const state = {view: '', query: '', lastSearch: '', cursor: null, page: 0, session: '', seen: new Set(), generation: 0, controller: null, busy: false, discovery: null, playerGeneration: 0};
const views = {
  home: ['DISCOVER', 'Home', 'Videos and posts from Mobster.'],
  shorts: ['DISCOVER', 'Shorts', 'Short videos from the public catalogue.'],
  music: ['LISTEN', 'Music', 'Music from the Mobster catalogue.'],
  history: ['YOUR ACTIVITY', 'Recent searches', 'Stored on this browser only.'],
  search: ['DISCOVER', 'Search', 'Relevant video results from Mobster’s search engine.']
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
  if (session) headers['X-Feed-Session'] = session;
  const response = await fetch(url, {headers, signal, cache:'no-store', credentials:'omit', referrerPolicy:'no-referrer'});
  const json = await response.json().catch(() => null);
  if (!response.ok || !json || Array.isArray(json)) throw Error(json?.code || 'api_unavailable');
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
    row.classList.add('text-card'); row.append(detail(title,meta));
    row.append(make('div','post-body',item.body || '')); return row;
  }
  if (isMusic) {
    row.append(thumbnail(item.thumbnailUrl,'music')); const button = make('button','card-action');
    button.type='button'; button.append(detail(title,meta)); button.setAttribute('aria-label','Play '+title);
    button.addEventListener('click',()=>play(item,session)); row.append(button,svg('play'));return row;
  }
  const thumb=thumbnail(item.thumbnailUrl,'video',durationLabel(item.durationMs));
  if (item.mediaType === 'image') {
    row.append(thumb,detail(title,meta));
    if(item.body)row.append(make('div','post-body',item.body)); return row;
  }
  if (url && (item.mediaType === 'video' || item.mediaType === 'audio') && item.playbackPolicy !== 'unavailable') {
    const button=make('button','card-action'); button.type='button'; button.setAttribute('aria-label','Play '+title);
    button.append(thumb,detail(title,meta)); button.addEventListener('click',()=>play(item,session));row.append(button);
  } else {
    row.append(thumb,detail(title,[meta,'Playback unavailable'].filter(Boolean).join(' · ')));
  }
  if(item.body)row.append(make('p','post-body',item.body));
  return row;
}
function closePlayer() {
  state.playerGeneration++;
  const old=el('media-slot').querySelector('video,audio');
  if(old){old.pause();old.removeAttribute('src');old.load();}
  el('media-slot').replaceChildren();el('player').hidden=true;el('player-status').textContent='';
}
el('close-player').addEventListener('click',closePlayer);
async function play(item,session) {
  closePlayer(); const generation=state.playerGeneration;
  el('player-title').textContent=item.title || 'Now playing';el('player-meta').textContent=item.creatorName || '';
  el('player').hidden=false;el('player-status').textContent='Preparing playback…';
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
    el('media-slot').append(media);el('player-status').textContent='';
    // A click initiates this only; browser may require another deliberate Play tap.
    try{await media.play();}catch{if(generation===state.playerGeneration)el('player-status').textContent='Press play to start.';}
  }catch{if(generation===state.playerGeneration)el('player-status').textContent='Playback unavailable. Try again from the item.';}
}
function renderHistory(){
  const rows=historyRows(storage.get('mobster.searchHistory',[]));
  storage.set('mobster.searchHistory',rows);
  el('content').replaceChildren();
  if(!rows.length)message('No recent searches','Search for a video to get started.',true);
  else message('');
  el('refresh').textContent='Clear';el('refresh').hidden=!rows.length;el('refresh').disabled=false;
  for(const row of rows){
    const article=make('div','history-row'); article.append(svg('history'));
    const launch=make('button','',row.query); launch.type='button';launch.addEventListener('click',()=>submitSearch(row.query));
    const remove=make('button','icon-button'); remove.type='button';remove.setAttribute('aria-label','Remove '+row.query);remove.append(svg('close'));
    remove.addEventListener('click',()=>{storage.set('mobster.searchHistory',rows.filter(x=>x.query!==row.query));renderHistory()});
    article.append(launch,remove);el('content').append(article);
  }
}
function renderHeading(){
  const [eye,title,subtitle]=views[state.view];
  el('eyebrow').textContent=eye;el('heading').textContent=state.view==='search'?'Search results':title;
  el('subtitle').textContent=state.view==='search'?state.query:subtitle;
  for(const link of document.querySelectorAll('[data-view]')){
    if(link.dataset.view===state.view)link.setAttribute('aria-current','page');else link.removeAttribute('aria-current');
  }
  el('content').className='content'+(['music','history'].includes(state.view)?' list':'');
  el('refresh').hidden=false;el('refresh').textContent='Refresh';el('refresh').disabled=false;
  el('more').hidden=true;el('more').disabled=false;
}
function switchView(view,query=''){
  if(!views[view])view='home';
  if(view==='search'&&!query.trim())view='home';
  state.controller?.abort();state.generation++;state.view=view;state.query=query;
  state.cursor=null;state.page=0;state.session='';state.seen=new Set();state.discovery=null;state.busy=false;
  el('content').replaceChildren();el('content').setAttribute('aria-busy','false');renderHeading();message('');
  if(view==='history')renderHistory();else void load();
}
async function load({append=false,refresh=false}={}){
  if(state.busy||state.view==='history')return;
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
      data=await api('feed',{surface:view,cursor:append?state.cursor:null},{session:append?state.session:'',signal});
      if(!Array.isArray(data.items)||typeof data.feedSessionToken!=='string')throw Error('invalid_response');
      rows=data.items;cursor=typeof data.nextCursor==='string'?data.nextCursor:null;hasMore=Boolean(cursor);
    }
    if(signal.aborted||generation!==state.generation)return;
    if(!append){el('content').replaceChildren();state.seen.clear();state.page=0;}else state.page++;
    state.cursor=cursor;state.discovery=discovery;if(view!=='search')state.session=data.feedSessionToken;
    for(const row of rows){
      const id=view==='search'?safeUrl(row.url):feedIdentity(row);
      if(!id||state.seen.has(id))continue;
      const card=view==='search'?openExternal(row):feedCard(row,view,state.session);
      if(!card)continue;
      state.seen.add(id);if(view==='search'){const article=make('article','media-card');article.append(card);el('content').append(article);}else el('content').append(card);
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
function submitSearch(raw){
  const q=raw.trim();if(!q)return;
  storage.set('mobster.searchHistory',addHistory(storage.get('mobster.searchHistory',[]),q));
  el('query').value=q;state.lastSearch=q;
  if(location.hash!=='#search')window.history.pushState(null,'','#search');
  switchView('search',q);
}
function navigate(){
  const requested=location.hash.slice(1)||'home';
  if(requested==='search'&&state.lastSearch){switchView('search',state.lastSearch);return;}
  switchView(requested==='search'?'home':requested);
}
el('search-form').addEventListener('submit',e=>{e.preventDefault();submitSearch(el('query').value);});
window.addEventListener('hashchange',navigate);
el('refresh').addEventListener('click',()=>{
  if(state.view==='history'){storage.set('mobster.searchHistory',[]);renderHistory();return;}
  if(state.view==='search'){void load({refresh: ['discovering','partial'].includes(state.discovery)});return;}
  void load();
});
el('more').addEventListener('click',()=>void load({append:true}));
navigate();
