export function safeUrl(value, { media = false } = {}) {
  if (typeof value !== 'string' || !value || value.length > 32768 || /[\u0000-\u0020\\]/u.test(value)) return null;
  try {
    const url = new URL(value);
    if (url.username || url.password || !url.hostname || !(media ? url.protocol === 'https:' : ['https:', 'http:'].includes(url.protocol))) return null;
    return url.href;
  } catch { return null; }
}
export function historyRows(raw, now = Date.now()) {
  if (!Array.isArray(raw)) return [];
  const cutoff = now - 90 * 86400000, seen = new Set();
  return raw.filter(row => {
    if (!row || typeof row.query !== 'string' || !row.query.trim() || row.query.length > 512 ||
        !Number.isFinite(row.at) || row.at < cutoff || row.at > now || seen.has(row.query.toLowerCase())) return false;
    seen.add(row.query.toLowerCase());
    return true;
  }).slice(0, 30);
}
export function addHistory(raw, query, now = Date.now()) {
  return historyRows([{query: query.trim(), at: now}, ...historyRows(raw, now)], now);
}
export function searchRows(data) {
  if (!Array.isArray(data?.results)) throw Error('invalid_response');
  return data.results.filter(x => x?.content_type === 'video' && safeUrl(x.url));
}
export function durationLabel(ms) {
  if (!Number.isFinite(ms) || ms < 1000) return '';
  const s = Math.floor(ms / 1000);
  return s >= 3600 ? [Math.floor(s / 3600), Math.floor(s % 3600 / 60).toString().padStart(2, '0'), (s % 60).toString().padStart(2, '0')].join(':')
    : Math.floor(s / 60) + ':' + (s % 60).toString().padStart(2, '0');
}
export function feedIdentity(row) {
  return typeof row?.contentId === 'string' ? row.contentId : null;
}
