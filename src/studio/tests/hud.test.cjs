const test = require('node:test');
const assert = require('node:assert/strict');

global.window = {};
require('../hud.js');
const {Hud} = window;

test('CS2 and Dota 2 have independent defaults and preserve the Dota minimap corner', () => {
  const cs = Hud.defaults('cs2'), dota = Hud.defaults('dota2');
  const get = (layout, id) => layout.blocks.find(block=>block.id===id);
  assert.notEqual(get(cs,'left').y,get(dota,'left').y);
  assert.ok(dota.blocks.every(block=>block.x>=25 || block.y<35));
  assert.ok(get(dota,'networth').enabled);
  assert.ok(get(dota,'abilities').enabled);
  assert.equal(get(cs,'networth'),undefined);
});

test('older layouts gain new discipline blocks and retain valid saved settings', () => {
  const saved = {accent:'#ff0066',blocks:[{id:'score',enabled:false,x:23,y:7,w:33,scale:1.5}]};
  const restored = Hud.layout('dota2',saved);
  assert.equal(restored.accent,saved.accent);
  assert.deepEqual(restored.blocks.find(b=>b.id==='score'),saved.blocks[0]);
  assert.ok(restored.blocks.find(b=>b.id==='networth'));
});

test('invalid layout dimensions and values stay within the editing surface', () => {
  const layout = Hud.layout('cs2',{accent:'url(invalid)',blocks:[{id:'score',w:300,x:95,y:NaN,scale:-3}]});
  const score=layout.blocks.find(b=>b.id==='score');
  assert.equal(score.x+score.w,100);
  assert.equal(score.scale,0.6);
  assert.equal(score.y,3);
  assert.equal(layout.accent,Hud.games.cs2.accent);
});

test('demo includes a bomb countdown and Dota ability and inventory telemetry', () => {
  const cs=Hud.sample('cs2'), dota=Hud.sample('dota2');
  assert.equal(cs.bomb,'planted');
  assert.equal(Hud.clock(cs.bombTimer),'0:32');
  assert.equal(Hud.clock(-65),'−1:05');
  assert.ok(dota.players.every(p=>Number.isFinite(p.networth)));
  const hero=dota.players[0];
  assert.equal(Hud.abilityText(hero.abilities[0],hero.hero),'lucent beam 4 (3 с)');
  assert.equal(Hud.abilityText(hero.inventory[1]),'magic wand ×7');
});
