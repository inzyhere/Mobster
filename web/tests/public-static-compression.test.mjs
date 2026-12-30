import test from 'node:test';
import assert from 'node:assert/strict';
import { createServer, request } from 'node:http';
import { mkdtemp, readFile, rm } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { brotliDecompressSync, gunzipSync } from 'node:zlib';
import { publicAssets, encodeAsset, chooseEncoding, staticResponse, buildCandidates } from '../tools/public-static-compression.mjs';

const root = fileURLToPath(new URL('../', import.meta.url));
const variants = ['identity', 'br', 'gzip'];

test('accept-encoding preferences and explicit exclusions', () => {
  for (const [value, expected] of [
    [undefined,'identity'], ['', 'identity'], ['gzip, br','br'], ['gzip;q=1, br;q=0','gzip'],
    ['br;q=0, gzip;q=0','identity'], ['*;q=0','null'], ['br;q=0.5, identity;q=0','br'],
    ['gzip;q=0.7, br;q=0.4, identity;q=0','gzip'], ['br;q=1.001, identity;q=0','null'],
    ['br, br;q=0, identity;q=0','null'], ['*;q=1, br;q=0','gzip'],
    ['zstd', 'identity'], ['identity;q=0, *;q=0','null'],
  ]) assert.equal(String(chooseEncoding(value,variants)), expected, String(value));
});

test('only reviewed assets, exact bytes, distinct strong validators, no overwrite', async () => {
  const stage = await mkdtemp(join(tmpdir(), 'mobster-static-'));
  try {
    const out = join(stage,'new');
    const m = await buildCandidates(root,out);
    assert.deepEqual(Object.keys(m.assets),publicAssets);
    for (const [path, reps] of Object.entries(m.assets)) {
      const original = await readFile(join(root,path));
      for (const coding of ['br','gzip']) {
        if (!(coding in reps)) continue;
        const bytes = await readFile(join(out,path+'.'+coding));
        assert.equal(bytes.length,reps[coding].bytes);
        assert.deepEqual((coding==='br'?brotliDecompressSync:gunzipSync)(bytes),original);
        assert.notEqual(reps[coding].etag,reps.identity.etag);
        assert.ok(bytes.length <= original.length*.9);
      }
      assert.deepEqual(await readFile(join(root,path)),original);
    }
    assert.ok(m.assets['public/assets/app.js'].br.bytes < m.assets['public/assets/app.js'].identity.bytes);
    assert.deepEqual(Object.keys(m.assets['public/assets/logo.svg']),['identity']);
    assert.throws(()=>encodeAsset('public/account.php',Buffer.from('secret')));
    assert.throws(()=>encodeAsset('public/assets/app.js',Buffer.alloc(2*1024*1024 + 1)));
    await assert.rejects(buildCandidates(root,out));
    await assert.rejects(buildCandidates(root,join(root,'oops')));
  } finally { await rm(stage,{recursive:true,force:true}); }
});

test('HTTP reference adapter: Brotli/gzip/identity, HEAD, variants and 304', async () => {
  const path='public/assets/app.js';
  const raw=await readFile(join(root,path));
  const reps=encodeAsset(path,raw);
  const server=createServer((req,res)=>{
    const response=staticResponse({path:req.url.slice(1),method:req.method,headers:req.headers},reps);
    if (!response) { res.writeHead(418,{'cache-control':'no-store'}).end(); return; }
    res.writeHead(response.status,response.headers).end(response.body);
  });
  await new Promise(r=>server.listen(0,'127.0.0.1',r));
  const get=(headers={},method='GET',route=path)=>new Promise((resolve,reject)=>{
    const req=request({host:'127.0.0.1',port:server.address().port,path:'/'+route,headers,method},res=>{
      const chunks=[];res.on('data',b=>chunks.push(b));res.on('end',()=>resolve({status:res.statusCode,headers:res.headers,body:Buffer.concat(chunks)}));
    }); req.on('error',reject);req.end();
  });
  try {
    const identity=await get();
    const br=await get({'accept-encoding':'br'});
    const gzip=await get({'accept-encoding':'gzip'});
    assert.deepEqual(identity.body,raw);
    assert.equal(br.headers['content-encoding'],'br');
    assert.equal(gzip.headers['content-encoding'],'gzip');
    assert.deepEqual(brotliDecompressSync(br.body),raw);
    assert.deepEqual(gunzipSync(gzip.body),raw);
    assert.equal(br.headers.vary,'Accept-Encoding');
    assert.equal(br.headers['content-length'],String(br.body.length));
    assert.notEqual(br.headers.etag,gzip.headers.etag);
    const head=await get({'accept-encoding':'br'},'HEAD');
    assert.equal(head.status,200);assert.equal(head.body.length,0);
    assert.equal(head.headers['content-length'],br.headers['content-length']);
    const conditional=await get({'accept-encoding':'br','if-none-match':br.headers.etag});
    assert.equal(conditional.status,304);assert.equal(conditional.body.length,0);
    assert.equal(conditional.headers.vary,'Accept-Encoding');
    assert.equal((await get({'accept-encoding':'gzip','if-none-match':br.headers.etag})).status,200);
    assert.equal((await get({'accept-encoding':'identity;q=0, *;q=0'})).status,406);
    for(const hdr of [{'range':'bytes=0-100'},{cookie:'session=secret'},{authorization:'Bearer secret'},{'if-match':'"tag"'}])
      assert.equal((await get(hdr)).status,418);
    assert.equal((await get({},'POST')).status,418);
    assert.equal((await get({},'GET','public/account.php')).status,418);
    assert.equal((await get({},'GET','public/assets/core.js')).status,418);
    assert.equal((await get({},'GET','public/assets/app.js?personal=1')).status,418);
  } finally { await new Promise(r=>server.close(r)); }
});
