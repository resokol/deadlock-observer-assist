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

test('terminal match state discards both deadlines and fallback native labels', async () => {
  const {BossClock} = await modulePromise;
  const clock = new BossClock();
  clock.observe({gameClock:'26:00',midBossRespawnAt:1680}, 100);
  assert.equal(clock.text(100), '2:00');
  clock.observe({matchEnded:true,gameClock:'5:10',midBossRespawnAt:540}, 500);
  assert.equal(clock.text(500), null);
  clock.observe({matchEnded:true,midBossTimer:'3:50'}, 600);
  assert.equal(clock.text(600), null);
  clock.observe({matchEnded:false,gameClock:'1:00',midBossRespawnAt:540}, 1000);
  assert.equal(clock.text(1000), '8:00');
});

test('visible boss countdown appears only in the final sixty seconds', async () => {
  const {visibleBossCountdown, BossClock} = await modulePromise;
  const clock = new BossClock();
  clock.observe({gameClock:'9:59',midBossRespawnAt:660},100);
  assert.equal(visibleBossCountdown(clock.text(100)), null);
  clock.observe({gameClock:'10:00',midBossRespawnAt:660},1100);
  assert.equal(visibleBossCountdown(clock.text(1100)), '1:00');
  assert.equal(visibleBossCountdown('0:01'), '0:01');
  assert.equal(visibleBossCountdown('0:00'), null);
  assert.equal(visibleBossCountdown('2:00'), null);
  assert.equal(visibleBossCountdown(null), null);
});
