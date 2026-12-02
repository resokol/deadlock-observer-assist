'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const { DEADLOCK_HUD_ORIGIN, POV_MATCH_URL, resolveGraphic, resolveBaseHUD } = require('../src/deadlock-graphics');

test('only packaged Deadlock HUD 0.4.14 live panels resolve', async () => {
  const routes = ['stats', 'hero-stats', 'player-card', 'fight-recap', 'hud'];
  for (const [index, route] of routes.entries()) {
    const url = DEADLOCK_HUD_ORIGIN + '/' + route + '/';
    const request = async (target, options) => {
      assert.equal(target, url);
      assert.equal(options.redirect, 'error');
      const script = route === 'hud' ? '/hud-active.js' : route + '.js';
      return new Response('<title>Карточка · Deadlock</title><script defer src="' + script + '"></script>', {
        headers: { 'Content-Type': 'text/html; charset=utf-8' },
      });
    };
    assert.equal(await (route === 'hud' ? resolveBaseHUD(request) : resolveGraphic(index, request)), url);
  }
  assert.equal(POV_MATCH_URL, 'http://127.0.0.1:53557/api/v1/pov/match');
});

test('rejects unknown pages, status codes and invalid graphic numbers', async () => {
  const wrongPage = () => Promise.resolve(new Response('<title>Deadlock</title>', {headers: {'Content-Type': 'text/html'}}));
  await assert.rejects(resolveGraphic(2, wrongPage), /недоступна/);
  await assert.rejects(resolveBaseHUD(() => Promise.resolve(new Response(null, {status: 404}))), /недоступна/);
  await assert.rejects(resolveGraphic(5, wrongPage), /номер/);
});
