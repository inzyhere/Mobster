// Use the exact server RP ID, never substitute location.hostname.
function decodeBase64Url(s) {
  if(typeof s!=='string'||!/^[A-Za-z0-9_-]+$/.test(s))throw Error('invalid_passkey_options');
  return Uint8Array.from(atob(s.replaceAll('-','+').replaceAll('_','/').padEnd(Math.ceil(s.length/4)*4,'=')),c=>c.charCodeAt(0));
}
export function encodeBase64Url(value){
  if(value==null)return null;
  return btoa(String.fromCharCode(...new Uint8Array(value))).replaceAll('+','-').replaceAll('/','_').replace(/=+$/,'');
}
export function decodeRequestOptions(json){
  if(!json||typeof json.rpId!=='string'||typeof json.challenge!=='string')throw Error('invalid_passkey_options');
  if(typeof globalThis.PublicKeyCredential?.parseRequestOptionsFromJSON==='function')return PublicKeyCredential.parseRequestOptionsFromJSON(json);
  const options={...json,challenge:decodeBase64Url(json.challenge)};
  if(Array.isArray(json.allowCredentials))options.allowCredentials=json.allowCredentials.map(c=>({...c,id:decodeBase64Url(c.id)}));
  return options;
}
export function serializeAssertion(credential){
  if(!credential||credential.type!=='public-key'||!credential.response)throw Error('invalid_passkey');
  if(typeof credential.toJSON==='function')return credential.toJSON();
  const r=credential.response;
  return {id:credential.id,rawId:encodeBase64Url(credential.rawId),type:credential.type,
    response:{clientDataJSON:encodeBase64Url(r.clientDataJSON),authenticatorData:encodeBase64Url(r.authenticatorData),
      signature:encodeBase64Url(r.signature),userHandle:encodeBase64Url(r.userHandle)},
    clientExtensionResults:credential.getClientExtensionResults?.()||{}};
}
export async function passkeySupported(){
  if(!globalThis.PublicKeyCredential||!globalThis.navigator?.credentials?.get)return false;
  if(typeof PublicKeyCredential.getClientCapabilities==='function'){
    try{const caps=await PublicKeyCredential.getClientCapabilities();if(caps.relatedOrigins===false)return false;}catch{}
  }
  return true;
}
export async function signInWithPasskey(request){
  const options=await request('passkey-options',{method:'POST',body:{},accountRequired:false});
  const credential=await navigator.credentials.get({publicKey:decodeRequestOptions(options.publicKey)});
  return request('passkey-verify',{method:'POST',body:{challengeId:options.challengeId,credential:serializeAssertion(credential)},accountRequired:false});
}
