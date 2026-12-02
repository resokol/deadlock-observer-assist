const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const file = require('node:path').join(__dirname, '../observer_assist/hud_web/match-clock.js');
const modulePromise = import('data:text/javascript;base64,' + fs.readFileSync(file).toString('base64'));

test('boss countdown follows one-second boundaries and freezes on stalled telemetry', async () => {
  const {BossClock} = await modulePromise;
  const clock = new BossClock();
  clock.observe({gameClock:'10:00',midBossRespawnAt:660}, 100);
  assert.equal(clock.text(100), '1:00');
  clock.observe({gameClock:'10:00',midBossRespawnAt:660}, 800);
  assert.equal(clock.text(1100), '0:59');
  assert.equal(clock.text(7000), '0:59');
  clock.observe({gameClock:'10:01',midBossRespawnAt:660}, 7100);
  assert.equal(clock.text(7100), '0:59');
  clock.observe({gameClock:'9:00',midBossRespawnAt:660}, 8000);
  assert.equal(clock.text(8000), '2:00');
  clock.observe({gameClock:'9:00',midBossRespawnAt:null}, 8100);
  assert.equal(clock.text(8100), null);
});
