const test = require('node:test');
const assert = require('node:assert/strict');
const { launchArgs } = require('../src/game-launch');

test('Steam broadcast launch sends the game-specific flags and executes the hide config once', () => {
  assert.deepEqual(launchArgs('cs2'), ['-applaunch', '730', '+exec', 'constellation_hide']);
  assert.deepEqual(launchArgs('dota2'), ['-applaunch', '570', '-gamestateintegration', '+exec', 'constellation_hide']);
  assert.throws(() => launchArgs('other'));
});
