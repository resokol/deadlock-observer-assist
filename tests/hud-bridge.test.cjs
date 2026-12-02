const test = require('node:test');
const assert = require('node:assert/strict');
const {createHudBridge} = require('../src/hud-bridge');

test('only the paired native HUD controls its session and acknowledges readiness',async t=>{
  const calls=[];
  let ready=false;
  const spectator={command:async(a,v)=>{calls.push([a,v]);return {enabled:true};},branding:async()=>calls.push(['branding'])};
  const bridge=await createHudBridge(spectator,()=>{ready=true;});
  t.after(()=>bridge.close());
  function send(action,token=bridge.env.CONSTELLATION_HUD_TOKEN,origin) {
    return fetch(bridge.env.CONSTELLATION_HUD_BRIDGE+'/command',{
      method:'POST',headers:{Authorization:'Bearer '+token,...(origin?{Origin:origin}:{})},
      body:JSON.stringify({action,value:3}),
    });
  }
  assert.equal((await send('ready','invalid')).status,403);
  assert.equal((await send('ready',undefined,'http://external.test')).status,403);
  assert.equal(ready,false);
  assert.equal((await send('ready')).status,200);
  assert.equal(ready,true);
  bridge.raise();
  assert.equal((await (await send('toggle')).json()).raiseSequence,1);
  assert.deepEqual(calls.at(-1),['toggle',3]);
});
