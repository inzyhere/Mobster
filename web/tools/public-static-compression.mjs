// Deterministic deployment candidates for first-party, account-independent assets.
// Not a proxy, web server or automatic production publisher.
import { createHash } from 'node:crypto';
import { mkdir, readFile, realpath, stat, writeFile } from 'node:fs/promises';
import { dirname, join, resolve, relative, isAbsolute, sep } from 'node:path';
import { constants, brotliCompressSync, gzipSync, brotliDecompressSync, gunzipSync } from 'node:zlib';
import { fileURLToPath } from 'node:url';

export const publicAssets = Object.freeze([
  'public/assets/app.js', 'public/assets/core.js', 'public/assets/styles.css',
  'public/assets/logo.svg', 'search/search.css', 'search/search.js',
]);
const maxBytes = 2 * 1024 * 1024;
const minBytes = 1024;
const digest = bytes => createHash('sha256').update(bytes).digest('hex');
const variant = (bytes, encoding, contentType, assetPath) => ({
  assetPath, encoding, contentType, bytes: bytes.length, sha256: digest(bytes),
  etag: '"sha256-' + digest(bytes) + '-' + encoding + '"',
});
const mime = path => path.endsWith('.js') ? 'text/javascript; charset=utf-8'
  : path.endsWith('.css') ? 'text/css; charset=utf-8' : 'image/svg+xml';
const within = (root, file) => {
  const p = relative(root, file);
  return p !== '' && p !== '..' && !p.startsWith('..' + sep) && !isAbsolute(p);
};

export function encodeAsset(path, source) {
  if (!publicAssets.includes(path) || !Buffer.isBuffer(source) || source.length > maxBytes) {
    throw new Error('Unapproved static asset or byte bound');
  }
  const type = mime(path);
  const representations = { identity: { ...variant(source, 'identity', type, path), body: source } };
  if (source.length < minBytes) return representations;
  for (const [encoding, body, decode] of [
    ['br', brotliCompressSync(source, { params: { [constants.BROTLI_PARAM_QUALITY]: 4 } }), brotliDecompressSync],
    ['gzip', gzipSync(source, { level: 6 }), gunzipSync],
  ]) {
    if (body.length <= source.length * 0.9 && decode(body).equals(source)) {
      representations[encoding] = { ...variant(body, encoding, type, path), body };
    }
  }
  return representations;
}

// A missing header is conservatively identity. q=0 is never acceptable.
// Malformed/duplicate entries are rejected for that coding, not preferred.
export function chooseEncoding(header, available) {
  if (header == null || header.trim() === '') return available.includes('identity') ? 'identity' : null;
  const qualities = new Map();
  for (const entry of header.split(',')) {
    const pieces = entry.trim().toLowerCase().split(';');
    const token = pieces[0].trim();
    if (!/^(?:[a-z0-9!#$%&'+.^_`|~-]+|\*)$/.test(token)) continue;
    let quality = 1;
    if (pieces.length > 1) {
      const match = pieces.length === 2 && /^\s*q\s*=\s*(0(?:\.\d{0,3})?|1(?:\.0{0,3})?)\s*$/.exec(pieces[1]);
      quality = match ? Number(match[1]) : 0;
    }
    qualities.set(token, qualities.has(token) ? Math.min(qualities.get(token), quality) : quality);
  }
  const q = coding => qualities.get(coding) ?? (coding === 'identity'
    ? (qualities.get('*') === 0 ? 0 : 1) : (qualities.get('*') ?? 0));
  return ['br', 'gzip', 'identity'].filter(c => available.includes(c) && q(c) > 0)
    .sort((a, b) => q(b) - q(a))[0] ?? null;
}

// Call only from a reviewed static server adapter. Decline all other traffic;
// the existing origin must handle range/preconditions/auth (never proxy them).
export function staticResponse({ path, method, headers }, representations) {
  if (!publicAssets.includes(path) || !['GET', 'HEAD'].includes(method)
      || ['authorization','cookie','range','if-range','if-match','if-unmodified-since','if-modified-since']
        .some(name => headers[name] !== undefined)) return null;
  if (!representations.identity || Object.values(representations).some(rep => rep.assetPath !== path)) return null;
  const encoding = chooseEncoding(headers['accept-encoding'], Object.keys(representations));
  if (!encoding) return { status: 406, headers: { vary: 'Accept-Encoding', 'cache-control': 'no-store' }, body: null };
  const selected = representations[encoding];
  const responseHeaders = {
    vary: 'Accept-Encoding', 'content-type': selected.contentType, etag: selected.etag,
    'cache-control': 'public, max-age=0, must-revalidate', 'x-content-type-options': 'nosniff',
  };
  if (encoding !== 'identity') responseHeaders['content-encoding'] = encoding;
  const tags = (headers['if-none-match'] ?? '').split(',').map(tag => tag.trim().replace(/^W\//, ''));
  if (tags.includes('*') || tags.includes(selected.etag)) {
    return { status: 304, headers: responseHeaders, body: null };
  }
  responseHeaders['content-length'] = String(selected.bytes);
  return { status: 200, headers: responseHeaders, body: method === 'HEAD' ? null : selected.body };
}

// Explicit, new staging directory outside the source tree; no overwrite of
// originals or public sidecars. The manifest binds each encoded byte stream.
export async function buildCandidates(webRoot, output) {
  webRoot = await realpath(webRoot);
  output = resolve(output);
  if (output === webRoot || within(webRoot, output)) throw new Error('Use an independent staging directory');
  const parent = await realpath(dirname(output));
  if (parent === webRoot || within(webRoot, parent)) throw new Error('Staging parent must be outside web root');
  output = join(parent, output.split(sep).at(-1));
  await mkdir(output, { recursive: false });
  const manifest = { version: 1, assets: {} };
  for (const path of publicAssets) {
    const file = await realpath(join(webRoot, path));
    if (file !== join(webRoot, path)) throw new Error('Symlinked source asset');
    const info = await stat(file);
    if (!info.isFile() || info.size > maxBytes) throw new Error('Unapproved source file size or type');
    const reps = encodeAsset(path, await readFile(file));
    const entry = {};
    for (const [coding, rep] of Object.entries(reps)) {
      const { body, ...meta } = rep;
      entry[coding] = meta;
      if (coding !== 'identity') {
        const dest = join(output, path + '.' + coding);
        await mkdir(dirname(dest), { recursive: true });
        await writeFile(dest, body, { flag: 'wx' });
      }
    }
    manifest.assets[path] = entry;
  }
  await writeFile(join(output, 'manifest.json'), JSON.stringify(manifest, null, 2) + '\n', { flag: 'wx' });
  return manifest;
}
if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  if (process.argv.length !== 3) throw new Error('Usage: node web/tools/public-static-compression.mjs NEW_STAGING_DIRECTORY');
  await buildCandidates(fileURLToPath(new URL('../', import.meta.url)), process.argv[2]);
}
