'use strict';

const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs/promises');
const os = require('node:os');
const path = require('node:path');
const http = require('node:http');
const { startService } = require('../src/live');
const { normalize } = require('../src/live/normalize');

const cs = {
  provider: { appid: 730 }, map: { name: 'de_nuke', round: 2, team_ct: { score: 2 }, team_t: { score: 0 } },
  round: { phase: 'live', bomb: 'planted' }, phase_countdowns: { phase_ends_in: '16.2' },
  allplayers: { '123': { name: 'Anchor', team: 'CT', state: { health: 42, armor: 95, money: 1500 },
    match_stats: { kills: 4, deaths: 1, assists: 2 }, weapons: { weapon_0: { name: 'weapon_m4a1', state: 'active' } } } },
  player: { steamid: '123' },
};
const dota = {
  provider: { appid: 570 },
  map: { game_state: 'DOTA_GAMERULES_STATE_GAME_IN_PROGRESS', clock_time: -15, radiant_score: 3, dire_score: 1, matchid: '55' },
  player: { team2: { player0: { steamid: '456', name: 'Mid', kills: 3, gold: 500, net_worth: 2500 } },
    team3: { player5: { steamid: '0', name: 'Bot', deaths: 1 } } },
  hero: { team2: { player0: { name: 'npc_dota_hero_lina', level: 8, health: 910, selected_unit: true } } },
  abilities: { team2: { player0: { ability0: { name: 'lina_dragon_slave', level: 4, cooldown: 5, can_cast: false } } } },
  items: { team2: { player0: { slot0: { name: 'item_bottle', charges: 2 }, slot1: { name: 'empty' } } } },
};

test('normalizes CS2 spectator and single-player feeds', () => {
  const snapshot = normalize('cs2', cs, 10);
  assert.deepEqual(snapshot.score, [2, 0]);
  assert.equal(snapshot.round, 3);
  assert.equal(snapshot.clock, 16.2);
  assert.equal(snapshot.focusId, '123');
  assert.equal(snapshot.players[0].weapon, 'weapon_m4a1');
  assert.equal(snapshot.players[0].health, 42);
  const local = normalize('cs2', { player: { ...cs.allplayers['123'], steamid: '123' } });
  assert.equal(local.players[0].team, 'CT');
  assert.equal(local.clock, null);
});

test('joins nested Dota 2 observer teams, heroes and items, and supports a local player', () => {
  const snapshot = normalize('dota2', dota);
  assert.deepEqual(snapshot.score, [3, 1]);
  assert.equal(snapshot.clock, -15);
  assert.equal(snapshot.players[0].team, 'Radiant');
  assert.equal(snapshot.players[0].hero, 'npc_dota_hero_lina');
  assert.deepEqual(snapshot.players[0].items, ['item_bottle']);
  assert.equal(snapshot.players[0].networth, 2500);
  assert.equal(snapshot.focusId, '456');
  assert.equal(snapshot.players[0].inventory[0].charges, 2);
  assert.equal(snapshot.players[0].abilities[0].cooldown, 5);
  assert.equal(snapshot.players[0].abilities[0].canCast, false);
  const sparse = normalize('dota2', { player: { team2: { player0: null, player1: { name: 'Mid' } } },
    hero: { team2: { player0: null } }, previously: dota, added: { items: true } });
  assert.equal(sparse.focusId, null);
  assert.deepEqual(sparse.players.map(p => p.name), ['Mid']);
  assert.deepEqual(sparse.players[0].inventory, []);
  assert.equal(sparse.players[0].health, null);
  assert.equal(snapshot.players[1].team, 'Dire');
  assert.equal(snapshot.players[1].id, 'team3/player5');
  assert.equal(snapshot.players[1].health, null);
  const local = normalize('dota2', { player: { name: 'Solo', steamid: '987', team_name: 'dire' } });
  assert.equal(local.focusId, '987');
  assert.equal(local.players[0].team, 'Dire');
});

test('isolates games, checks host/origin/token, streams data and layout, persists across restart', async t => {
  const dir = await fs.mkdtemp(path.join(os.tmpdir(), 'gsi-test-'));
  let service = await startService(dir, { port: 0 });
  t.after(async () => { await service.close(); await fs.rm(dir, { recursive: true, force: true }); });
  const url = route => service.baseURL + route;
  const token = game => service.config(game).match(/"token" "([a-f0-9]+)"/)[1];
  const csToken = token('cs2');
  const dotaToken = token('dota2');
  assert.notEqual(csToken, dotaToken);
  const send = (game, payload, tok) => fetch(url('/' + game + '/gsi'), {
    method: 'POST', body: JSON.stringify({ ...payload, auth: { token: tok } }),
  });
  const history = game => fetch(url('/' + game + '/history')).then(r => r.json());
  assert.equal((await send('dota2', cs, csToken)).status, 403);
  assert.equal((await send('cs2', dota, csToken)).status, 400);
  assert.equal((await fetch(url('/cs2/events'), { headers: { Origin: 'https://other.invalid' } })).status, 403);
  const wrongHostStatus = await new Promise((resolve, reject) => {
    http.get(url('/cs2/history'), { headers: { host: 'bad.invalid' } }, res => {
      res.resume();
      resolve(res.statusCode);
    }).on('error', reject);
  });
  assert.equal(wrongHostStatus, 403);
  assert.equal((await fetch(url('/studio/editor.js'))).status, 404);
  assert.equal((await fetch(url('/dota2/gsi'), { method: 'POST', body: 'x'.repeat(1024 * 1024 + 1) })).status, 413);
  assert.deepEqual(await history('cs2'), []);
  const stream = await fetch(url('/cs2/events'), { headers: { Origin: 'null' } });
  assert.equal(stream.headers.get('access-control-allow-origin'), 'null');
  const reader = stream.body.getReader();
  const next = async () => Buffer.from((await reader.read()).value).toString();
  assert.match(await next(), /: connected/);
  assert.equal((await send('dota2', dota, dotaToken)).status, 200);
  assert.equal((await send('cs2', cs, csToken)).status, 200);
  const state = JSON.parse((await next()).match(/^data: (.+)/m)[1]);
  assert.equal(state.game, 'cs2');
  assert.deepEqual(state.score, [2, 0]);
  assert.deepEqual((await history('dota2')).map(s => s.game), ['dota2']);
  const layout = { version: 1, blocks: [{ id: 'clock', enabled: true, x: 49, y: 1 }] };
  await service.setLayout('cs2', layout);
  assert.match(await next(), /event: layout/);
  assert.equal(await fetch(url('/dota2/layout')).then(r => r.json()), null);
  await reader.cancel();
  await service.close();
  service = await startService(dir, { port: 0 });
  assert.equal(token('cs2'), csToken);
  assert.deepEqual(service.getLayout('cs2'), layout);
  assert.deepEqual((await history('cs2')).map(s => s.focusId), ['123']);
});
