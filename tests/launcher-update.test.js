const test = require('node:test');
const assert = require('node:assert/strict');
const {check} = require('../src/launcher-update');
test('compares the launcher version independently of manager releases',async()=>{
  for (const [current,latest,state] of [['0.3.2','0.3.10','available'],['0.3.3','0.3.3','current'],['0.4.0','0.3.3','ahead']]) {
    const result=await check(current,async url=>{assert.match(new URL(url).pathname,/constellation-downloads\/latest\.json$/);return Response.json({version:latest});});
    assert.equal(result.state,state);
  }
});
test('unavailable private channel and broken metadata never report current',async()=>{
  await assert.rejects(check('0.3.3',async()=>new Response(null,{status:404})),/HTTP 404/);
  await assert.rejects(check('0.3.3',async()=>Response.json({version:'unknown'})));
});

test('a repeated check can see a release published while a previous CDN response is cached', async () => {
  const cache = new Map();
  let published = '0.3.6';
  async function cdn(url) {
    if (!cache.has(url)) cache.set(url, published);
    return Response.json({version:cache.get(url)});
  }
  assert.equal((await check('0.3.6',cdn)).state,'current');
  published = '0.3.7';
  assert.equal((await check('0.3.6',cdn)).latest,'0.3.7');
});
