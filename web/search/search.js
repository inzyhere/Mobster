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


const list = el('suggestions');
let suggestions = [], activeSuggestion = -1, suggestTimer, suggestController, suggestGeneration = 0;
let composing = false;

function popupClose() {
  list.hidden = true;
  list.replaceChildren();
  suggestions = [];
  activeSuggestion = -1;
  query.setAttribute('aria-expanded', 'false');
  query.removeAttribute('aria-activedescendant');
}

function cancelSuggestions() {
  clearTimeout(suggestTimer);
  suggestController?.abort();
  suggestController = null;
  suggestGeneration++;
  popupClose();
}

function selectSuggestion(index) {
  if (!suggestions.length) return;
  activeSuggestion = (index + suggestions.length) % suggestions.length;
  [...list.children].forEach((option, i) =>
    option.setAttribute('aria-selected', String(i === activeSuggestion)));
  const option = list.children[activeSuggestion];
  query.setAttribute('aria-activedescendant', option.id);
  // Scroll only inside the overlay, not the underlying result page.
  if (option.offsetTop < list.scrollTop) list.scrollTop = option.offsetTop;
  if (option.offsetTop + option.offsetHeight > list.scrollTop + list.clientHeight)
    list.scrollTop = option.offsetTop + option.offsetHeight - list.clientHeight;
}

function chooseSuggestion(index) {
  const title = suggestions[index];
  if (!title) return;
  cancelSuggestions();
  query.value = title;
  el('form').requestSubmit();
}

function openSuggestions(data) {
  if (!Array.isArray(data?.suggestions)) return;
  const seen = new Set();
  suggestions = data.suggestions.slice(0,6).filter(title => {
    if (typeof title !== 'string' || !title.trim() || title.length > 512 ||
        /[\u0000-\u001f\u007f]/u.test(title)) return false;
    const key = title.trim().toLocaleLowerCase();
    if (seen.has(key)) return false;
    seen.add(key);
    return true;
  }).map(title => title.trim());
  if (!suggestions.length) return;
  suggestions.forEach((title, i) => {
    const option = node('li','',title);
    option.id = 'suggestion-' + i;
    option.dir = 'auto';
    option.setAttribute('role','option');
    option.setAttribute('aria-selected','false');
    option.addEventListener('pointerdown', event => event.preventDefault());
    option.addEventListener('click', () => chooseSuggestion(i));
    list.append(option);
  });
  list.hidden = false;
  query.setAttribute('aria-expanded','true');
}

async function fetchSuggestions(prefix, generation) {
  if (generation !== suggestGeneration || query.value.trim() !== prefix ||
      document.activeElement !== query || document.hidden) return;
  const controller = suggestController = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 8000);
  try {
    const res = await fetch('/', {method:'POST', headers:{'Content-Type':'application/json'},
      body:JSON.stringify({q:prefix, kind:'suggest'}), signal:controller.signal,
      credentials:'omit', cache:'no-store', referrerPolicy:'no-referrer'});
    if (!res.ok) return;
    const data = await res.json();
    if (generation === suggestGeneration && query.value.trim() === prefix &&
        document.activeElement === query && !document.hidden) openSuggestions(data);
  } catch { /* Optional local hints must not disturb results or submit. */ }
  finally {
    clearTimeout(timeout);
    if (suggestController === controller) suggestController = null;
  }
}

function scheduleSuggestions() {
  cancelSuggestions();
  const prefix = query.value.trim();
  if (composing || Array.from(prefix).length < 2 || (current && prefix === current.q) ||
      document.activeElement !== query || document.hidden) return;
  const generation = suggestGeneration;
  suggestTimer = setTimeout(() => fetchSuggestions(prefix, generation), 260);
}

function updateControls(state) {
  const editing = query.value.trim() !== state.q;
  more.disabled = refresh.disabled = !!state.busy || editing;
}

function cancelLoad(state) {
  if (!state) return;
  clearTimeout(state.timer);
  state.controller?.abort();
  state.controller = null;
  state.busy = false;
  results.setAttribute('aria-busy','false');
}

function cancel() {
  cancelLoad(current);
  current = null;
}

function schedule(state, seconds) {
  state.timer = setTimeout(() => {
    if (state !== current || document.hidden || query.value.trim() !== state.q) return;
    load(state, 'refresh');
  }, seconds * 1000);
}

async function load(state, action) {
  if (!state || state !== current || state.busy ||
      query.value.trim() !== state.q || document.hidden) return;
  clearTimeout(state.timer);
  state.busy = true;
  updateControls(state);
  const nextPage = action === 'more';
  const page = nextPage ? state.page + 1 : 0;
  const payload = {q:state.q, page:String(page)};
  if (nextPage && state.cursor) payload.cursor = state.cursor;
  if (action === 'refresh') payload.refresh = '1';
  status.textContent = nextPage ? 'Loading more videos…' : action === 'submit' ? 'Searching…' :
    state.seen.size ? state.seen.size + ' videos · Checking for more…' : 'Checking for videos…';
  results.setAttribute('aria-busy','true');
  const controller = state.controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 30000);
  const stillCurrent = () => state === current && state.controller === controller &&
    query.value.trim() === state.q;
  try {
    const res = await fetch('/', {method:'POST', headers:{'Content-Type':'application/json'},
      body:JSON.stringify(payload), signal:controller.signal, credentials:'omit', cache:'no-store',
      referrerPolicy:'no-referrer'});
    if (!res.ok) throw new Error(String(res.status));
    const data = await res.json();
    if (!stillCurrent()) return;
    const rows = searchRows(data);
    // A submitted different query clears the previous result set once; every
    // subsequent first-page poll appends only new identities. Existing cards
    // stay mounted, with their images, focus, ranking and scroll position.
    rows.forEach(row => addVideo(row, state));
    const nextCursor = typeof data.next_cursor === 'string' ? data.next_cursor : '';
    if (nextPage || !state.firstPageLoaded) {
      state.page = page;
      state.cursor = nextCursor;
      state.hasMore = data.has_more === true && page < 100;
      state.firstPageLoaded = true;
    } else if (state.page === 0 && !state.hasMore && data.has_more === true) {
      state.cursor = nextCursor;
      state.hasMore = true;
    }
    // A newer first page must not invalidate a previously issued pagination
    // cursor. Only the next-page response advances that cursor.
    more.hidden = !state.hasMore;
    refresh.hidden = state.page > 0;
    const n = state.seen.size;
    const pending = ['discovering','partial'].includes(data.discovery);
    const elapsed = performance.now() - state.start;
    const polling = !nextPage && state.page === 0 && (data.discovery === 'discovering' || (n > 0 && data.discovery === 'partial')) &&
      'recheck_after_seconds' in data && !state.deferred && state.poll < 4 &&
      elapsed < 24000;
    // Workers can finish publisher verification after the quick poll window.
    // Spend at most one additional read on the same submitted first page.
    // Respect a concrete server delay, or check at roughly 50s. Never
    // redispatch a provider, reset cards, or continue after an edit/leave.
    const advised = data.recheck_after_seconds;
    const lateDelay = Number.isInteger(advised) && advised >= 10 && advised <= 95
      ? advised : Math.max(10, Math.ceil((50000 - elapsed) / 1000));
    const late = !nextPage && state.page === 0 && pending &&
      'recheck_after_seconds' in data && !state.deferred && !polling &&
      elapsed + lateDelay*1000 <= 120000;
    function finalRead() {
      state.deferred = true;
      schedule(state,lateDelay);
    }
    if (n) {
      status.textContent = n + (n === 1 ? ' video' : ' videos') + (pending ? ' · More may appear on refresh' : '');
      if (polling) schedule(state, [2,3,5,9][state.poll++]);
      else if (late) finalRead();
    } else if (!more.hidden) {
      status.textContent = 'No matches on this page. Try more videos.';
    } else if (!nextPage && pending && 'recheck_after_seconds' in data && !state.deferred) {
      if (polling) {
        status.textContent = 'Looking for videos across more sources…';
        schedule(state, [2,3,5,9][state.poll++]);
      } else if (late) {
        status.textContent = 'Looking for videos across more sources…';
        finalRead();
      } else {
        status.textContent = 'No matches yet. Refresh later or try a different search.';
      }
    } else {
      status.textContent = data.discovery === 'unavailable' ? 'Search is temporarily unavailable. Try again later.'
        : data.discovery === 'limited' ? 'No verified videos found. Try a different search.'
        : 'No matches yet. Try another search or check again later.';
    }
  } catch (err) {
    if (!stillCurrent()) return;
    status.textContent = err.message === '429' ? 'Too many requests. Please wait before trying again.'
      : 'Couldn’t load videos. Please try again.';
    refresh.hidden = state.page > 0;
  } finally {
    clearTimeout(timeout);
    if (state === current && state.controller === controller) {
      state.controller = null;
      state.busy = false;
      updateControls(state);
      results.setAttribute('aria-busy','false');
    }
  }
}

el('form').onsubmit = event => {
  event.preventDefault();
  const q = query.value.trim();
  if (!q) return query.focus();
  cancelSuggestions();
  if (current?.q !== q) {
    cancel();
    results.replaceChildren();
    more.hidden = refresh.hidden = true;
    current = {q, seen:new Set(), page:0, poll:0, start:performance.now()};
  } else {
    cancelLoad(current);
    current.poll = 0;
    current.deferred = false;
    current.start = performance.now();
  }
  document.body.classList.add('active');
  el('matches').hidden = false;
  query.blur();
  load(current, 'submit');
};
query.oninput = () => {
  if (current && query.value.trim() !== current.q) {
    cancelLoad(current);
    updateControls(current);
    status.textContent = 'Results for “' + current.q + '”';
  } else if (current) {
    updateControls(current);
    status.textContent = current.seen.size + (current.seen.size === 1 ? ' video' : ' videos');
  }
  scheduleSuggestions();
};
query.addEventListener('focus', scheduleSuggestions);
query.addEventListener('blur', cancelSuggestions);
query.addEventListener('compositionstart', () => { composing = true; cancelSuggestions(); });
query.addEventListener('compositionend', () => { composing = false; scheduleSuggestions(); });
query.addEventListener('keydown', event => {
  if (composing || event.isComposing) return;
  if (event.key === 'Escape') {
    if (!list.hidden) { event.preventDefault(); cancelSuggestions(); }
    return;
  }
  if (list.hidden) return;
  if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
    event.preventDefault();
    selectSuggestion(activeSuggestion < 0 ? (event.key === 'ArrowDown' ? 0 : suggestions.length - 1)
      : activeSuggestion + (event.key === 'ArrowDown' ? 1 : -1));
  } else if (event.key === 'Enter' && activeSuggestion >= 0) {
    event.preventDefault();
    chooseSuggestion(activeSuggestion);
  }
});
refresh.onclick = () => load(current,'refresh');
more.onclick = () => load(current,'more');
document.addEventListener('visibilitychange', () => {
  if (document.hidden) {
    clearTimeout(current?.timer);
    cancelSuggestions();
  }
});
