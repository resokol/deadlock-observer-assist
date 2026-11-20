const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const { join } = require('node:path');
const test = require('node:test');
const vm = require('node:vm');

const source = readFileSync(join(__dirname, 'observer_minimap_probe.js'), 'utf8');

function panel(id, classes = [], position = null) {
  return {
    id, classes, style: { position }, visible: true, children: [],
    BHasClass(name) { return this.classes.includes(name); },
    GetParent() { return this.parent ?? null; },
    Children() { return this.children; },
    FindChildTraverse(name) { return this.children.find(child => child.id === name) ?? null; },
  };
}

function run(hudClasses, markers) {
  const hud = panel('Hud', hudClasses);
  const minimap = panel('hud_minimap');
  hud.children = [minimap];
  minimap.parent = hud;
  minimap.children = markers;
  const pending = [];
  const messages = [];
  const $ = {
    GetContextPanel: () => minimap,
    Msg: line => messages.push(JSON.parse(line.slice('[ObserverMinimapProbe] '.length))),
    Schedule: (_, callback) => pending.push(callback),
  };
  vm.runInNewContext(source, { $ });
  return { messages, tick: () => pending.shift()() };
}

test('reports moving visible hero coordinates and skips objectives, dead and hidden panels', () => {
  const markers = [
    panel('', ['active', 'player', 'map_button', 'team1'], '78.590012% 50.791405% 0.0%'),
    panel('', ['active', 'player', 'map_button', 'team2'], '10% 20% 0%'),
    panel('', ['active', 'map_button', 'team2', 'boss'], '30% 40% 0%'),
    panel('', ['active', 'player', 'map_button', 'team2', 'PlayerDead'], '40% 50% 0%'),
    panel('', ['player', 'map_button', 'team2'], '50% 60% 0%'),
    { ...panel('', ['active', 'player', 'map_button', 'team2'], '50% 60% 0%'), visible: false },
  ];
  const { messages, tick } = run(['spec_mode'], markers);
  assert.deepEqual(messages[0].players.map(p => p.team), [1, 2]);
  assert.ok(Math.abs(messages[0].players[0].x - .78590012) < 1e-7);
  assert.ok(Math.abs(messages[0].players[0].y - .50791405) < 1e-7);
  markers[0].style.position = '86.499184% 40.142048% 0.0%';
  tick();
  assert.ok(Math.abs(messages[1].players[0].x - .86499184) < 1e-7);
});

test('fails closed in player mode and when a local player node is present', () => {
  const hero = panel('', ['active', 'player', 'map_button', 'team1'], '10% 20% 0%');
  assert.equal(run([], [hero]).messages[0].state, 'waiting_for_observer');
  hero.classes.push('localplayer');
  assert.equal(run(['spec_mode'], [hero]).messages[0].state, 'waiting_for_observer');
});

test('logs numeric layout offsets as diagnostics when inline position is unavailable', () => {
  const hero = panel('', ['active', 'player', 'map_button', 'team1']);
  hero.actualxoffset = 23;
  hero.actualyoffset = 57;
  const { messages } = run(['spec_mode'], [hero]);
  assert.equal(messages[0].players.length, 0);
  assert.deepEqual(messages[0].positionUnavailable, [{ slot: 0, team: 1, offsetX: 23, offsetY: 57 }]);
});
