import {safeUrl, searchRows, durationLabel} from './core.js';

const el = id => document.getElementById(id);
const query = el('query'), results = el('results'), status = el('status');
const more = el('more'), refresh = el('refresh');
let current;

function theme(dark) {
  document.documentElement.classList.toggle('dark', dark);
  el('theme').setAttribute('aria-pressed', String(dark));
}
theme(matchMedia('(prefers-color-scheme: dark)').matches);
el('theme').onclick = () => theme(!document.documentElement.classList.contains('dark'));

function node(tag, className, text) {
  const n = document.createElement(tag);
  n.className = className;
  if (text) n.textContent = text;
  return n;
}

function addVideo(row, state) {
  const href = safeUrl(row.url, {media:true});
  if (!href || state.seen.has(href) || typeof row.title !== 'string' || !row.title.trim()) return;
  state.seen.add(href);
  const link = node('a','card');
  link.href = href;
  link.target = '_blank';
  link.rel = 'noopener noreferrer';
  const frame = node('div','preview');
  const thumb = safeUrl(row.thumbnail_url, {media:true});
  if (thumb) {
    const img = new Image();
    img.alt = '';
    img.loading = 'lazy';
    img.referrerPolicy = 'no-referrer';
    img.onerror = () => img.remove();
    img.src = thumb;
    frame.append(img);
  }
  const time = /^\d{1,3}:\d\d(?::\d\d)?$/.test(row.duration)
    ? row.duration : durationLabel(Number(row.duration) * 1000);
  if (time) frame.append(node('span','time',time));
  const title = node('h2','',row.title);
  title.dir = 'auto';
  const source = new URL(href).hostname.replace(/^www\./,'');
  link.append(frame, title, node('span','detail',source + ' ↗'));
  results.append(link);
}

function cancel() {
  clearTimeout(current?.timer);
  current?.controller?.abort();
  current = null;
}

function schedule(state, seconds) {
  state.timer = setTimeout(() => {
    if (state !== current || document.hidden || query.value.trim() !== state.q) return;
    if (state.seen.size && (window.scrollY > 0 || results.contains(document.activeElement))) return;
    load(state, 'refresh');
  }, seconds * 1000);
}

async function load(state, action) {
  if (!state || state !== current || state.busy) return;
  clearTimeout(state.timer);
  state.busy = more.disabled = refresh.disabled = true;
  const append = action === 'more';
  const page = append ? state.page + 1 : 0;
  const payload = {q:state.q, page:String(page)};
  if (append && state.cursor) payload.cursor = state.cursor;
  if (action === 'refresh') payload.refresh = '1';
  status.textContent = append ? 'Loading more videos…' : action === 'submit' ? 'Searching…' : 'Checking for videos…';
  results.setAttribute('aria-busy','true');
  const controller = state.controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 30000);
  try {
    const res = await fetch('/', {method:'POST', headers:{'Content-Type':'application/json'},
      body:JSON.stringify(payload), signal:controller.signal, credentials:'omit', cache:'no-store'});
    if (!res.ok) throw new Error(String(res.status));
    const data = await res.json();
    if (state !== current) return;
    const rows = searchRows(data);
    if (!append) {
      state.seen.clear();
      results.replaceChildren();
    }
    rows.forEach(row => addVideo(row, state));
    state.page = page;
    state.cursor = typeof data.next_cursor === 'string' ? data.next_cursor : '';
    more.hidden = data.has_more !== true || page >= 100;
    refresh.hidden = append || page > 0;
    const n = state.seen.size;
    const pending = ['discovering','partial'].includes(data.discovery);
    const polling = !append && data.discovery === 'discovering' && 'recheck_after_seconds' in data
      && !state.deferred && state.poll < 4 && performance.now() - state.start < 24000;
    if (n) {
      status.textContent = n + (n === 1 ? ' video' : ' videos') + (pending ? ' · More may appear on refresh' : '');
      if (polling) schedule(state, [2,3,5,9][state.poll++]);
    } else if (!more.hidden) {
      status.textContent = 'No matches on this page. Try more videos.';
    } else if (!append && pending && 'recheck_after_seconds' in data && !state.deferred) {
      const delay = data.recheck_after_seconds;
      if (polling) {
        status.textContent = 'Looking for videos across more sources…';
        schedule(state, [2,3,5,9][state.poll++]);
      } else if (Number.isInteger(delay) && delay >= 10 && delay <= 95) {
        state.deferred = true;
        status.textContent = 'Waiting for a publisher. We’ll check again in ' + delay + ' seconds.';
        schedule(state, delay);
      } else {
        status.textContent = 'No matches yet. Refresh later or try a different search.';
      }
    } else {
      status.textContent = data.discovery === 'unavailable' ? 'Search is temporarily unavailable. Try again later.'
        : data.discovery === 'limited' ? 'No verified videos found. Try a different search.'
        : 'No matches yet. Try another search or check again later.';
    }
  } catch (err) {
    if (current !== state) return;
    status.textContent = err.message === '429' ? 'Too many requests. Please wait before trying again.'
      : 'Couldn’t load videos. Please try again.';
    refresh.hidden = state.page > 0;
  } finally {
    clearTimeout(timeout);
    if (current === state) {
      state.busy = more.disabled = refresh.disabled = false;
      results.setAttribute('aria-busy','false');
    }
  }
}

el('form').onsubmit = event => {
  event.preventDefault();
  const q = query.value.trim();
  if (!q) return query.focus();
  cancel();
  results.replaceChildren();
  more.hidden = refresh.hidden = true;
  document.body.classList.add('active');
  el('matches').hidden = false;
  current = {q, seen:new Set(), page:0, poll:0, start:performance.now()};
  query.blur();
  load(current, 'submit');
};
query.oninput = () => {
  if (current && query.value.trim() === current.q) return;
  cancel();
  results.replaceChildren();
  el('matches').hidden = true;
  if (!query.value) document.body.classList.remove('active');
};
refresh.onclick = () => load(current,'refresh');
more.onclick = () => load(current,'more');
document.addEventListener('visibilitychange', () => {
  if (document.hidden) clearTimeout(current?.timer);
});
