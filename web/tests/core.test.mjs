import test from 'node:test';
import assert from 'node:assert/strict';
import {safeUrl, historyRows, addHistory, searchRows, durationLabel} from '../public/assets/core.js';
test('only safe navigation and HTTPS media URLs',()=>{
  assert.equal(safeUrl('javascript:alert(1)'),null);
  assert.equal(safeUrl('https://user:pass@example.com'),null);
  assert.equal(safeUrl('http://example.com/video',{media:true}),null);
  assert.equal(safeUrl('https://example.com/video',{media:true}),'https://example.com/video');
  assert.equal(safeUrl('http://example.com/video'),'http://example.com/video');
});
test('video search never shows documents or unsafe URLs',()=>{
  const video={content_type:'video',url:'https://example.com/watch'};
  assert.deepEqual(searchRows({results:[video,{content_type:'web',url:'https://example.com/article'},{content_type:'video',url:'javascript:alert(0)'}]}),[video]);
  assert.throws(()=>searchRows({items:[]}));
});
test('guest history deduplicates, expires and caps',()=>{
  const now=100*86400000;
  let rows=addHistory([{query:'old',at:0},{query:'A',at:now-100}],'a',now);
  assert.deepEqual(rows,[{query:'a',at:now}]);
  rows=historyRows(Array.from({length:35},(_,i)=>({query:'query '+i,at:now-i})),now);
  assert.equal(rows.length,30);
});
test('duration formatting',()=>{
  assert.equal(durationLabel(3605000),'1:00:05');
  assert.equal(durationLabel(65000),'1:05');
  assert.equal(durationLabel(null),'');
});
