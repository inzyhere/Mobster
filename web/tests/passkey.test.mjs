import test from 'node:test';
import assert from 'node:assert/strict';
import {decodeRequestOptions,encodeBase64Url,serializeAssertion} from '../public/assets/v3/passkey-web.js';
test('preserve exact original RP and decode challenge and IDs',()=>{
  const data={rpId:'accounts.example.org',challenge:'AAEC',allowCredentials:[{type:'public-key',id:'AwQ'}]};
  const options=decodeRequestOptions(data);assert.equal(options.rpId,data.rpId);
  assert.deepEqual([...options.challenge],[0,1,2]);assert.deepEqual([...options.allowCredentials[0].id],[3,4]);
});
test('serialize signed assertion base64url without changing bytes',()=>{
  const bytes=Uint8Array.from([255,1,2]).buffer;
  const result=serializeAssertion({id:'id',type:'public-key',rawId:bytes,response:{clientDataJSON:bytes,authenticatorData:bytes,signature:bytes,userHandle:null}});
  assert.equal(result.response.signature,'_wEC');assert.equal(result.response.userHandle,null);assert.equal(encodeBase64Url(bytes),'_wEC');
});
