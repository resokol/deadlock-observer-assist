const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const { join } = require('node:path');
const test = require('node:test');
const vm = require('node:vm');

const source = () => readFileSync(join(__dirname, 'observer_telemetry.js'), 'utf8');

function panel(id, props = {}, children = []) {
  const node = {
    id, children, classes: [], style: {}, visible: true, actualxoffset: 0, actualyoffset: 0,
    BHasClass(name) { return this.classes.includes(name); },
    GetClasses() { return this.classes; },
    GetParent() { return this.parent ?? null; },
    Children() { return this.children; },
    FindChildTraverse(id) {
      return this.children.find(child => child.id === id) ??
        this.children.map(child => child.FindChildTraverse(id)).find(Boolean) ?? null;
    },
    FindChildrenWithClassTraverse(name) {
      return this.children.flatMap(child =>
        [...(child.BHasClass(name) ? [child] : []), ...child.FindChildrenWithClassTraverse(name)]);
    },
    GetAttributeString(name, fallback) { return this.attributes?.[name] ?? fallback; },
    GetAttributeInt(name, fallback) { return this.attributes?.[name] ?? fallback; },
    ...props,
  };
  for (const child of children) child.parent = node;
  return node;
}

function marker(hero, team, classes = []) {
  return panel('', { classes: ['active', 'player', 'map_button', `team${team}`, ...classes],
    style: { position: '25% 50% 0%' } }, [panel('MainImage', {
    attributes: { src: `file://{images}/heroes/${hero}_mm.psd` },
  })]);
}

function portrait(hero, x) {
  return panel('', { paneltype: 'CitadelHudTopBarPlayer', actualxoffset: x }, [
    panel('HeroImageArea', {}, [panel('HeroBadge', { classes: [`hero_${hero}`] })]),
  ]);
}

function run(markers, roster, observing = true) {
  const minimap = panel('hud_minimap', { actuallayoutwidth: 360, actuallayoutheight: 360,
    actualxoffset: 20, actualyoffset: 10 }, markers);
  const hud = panel('Hud', { classes: observing ? ['spec_mode', ...(roster.length === 8 ? ['gamemode_streetbrawl'] : [])] : [],
    actuallayoutwidth: 1920, actuallayoutheight: 1080 }, [
    panel('MinimapParent', { actualxoffset: 1520, actualyoffset: 710 }, [minimap]),
    panel('TopBar', {}, [
      panel('TeamFriendly', {}, [panel('PlayersContainer', {}, roster.slice(0, Math.floor(roster.length / 2)))]),
      panel('TeamEnemy', {}, [panel('PlayersContainer', {}, roster.slice(Math.floor(roster.length / 2)))]),
    ]),
  ]);
  return { hud, ...runContext(minimap) };
}

function runContext(context) {
  const messages = [];
  const wire = [];
  const parts = [];
  const pending = [];
  vm.runInNewContext(source(), { $: {
    GetContextPanel: () => context,
    Msg: line => {
      wire.push(line);
      const packet = JSON.parse(line.slice('[ObserverTelemetry] '.length));
      if (packet.version === 2) {
        parts.push(packet.part);
        if (parts.length === packet.total) {
          messages.push(JSON.parse(parts.join('')));
          parts.length = 0;
        }
      } else {
        messages.push(packet);
      }
    },
    Schedule: (_, fn) => pending.push(fn),
  } });
  return { messages, wire, tick: () => pending.shift()() };
}

const heroes = ['nano', 'haze', 'geist', 'dynamo', 'lash', 'yamato',
  'viscous', 'bebop', 'shiv', 'mirage', 'infernus', 'abrams'];
const roster = () => heroes.map((hero, index) => portrait(hero, 300 + 60 * index)).reverse();

test('joins a visible minimap marker to its portrait by identity and screen order', () => {
  const hero = marker('haze', 2);
  const live = run([hero, marker('bebop', 2, ['PlayerDead'])], roster());
  const first = live.messages[0];
  assert.equal(first.state, 'sample');
  assert.deepEqual(first.map, [1540 / 1920, 720 / 1080, 360 / 1920, 360 / 1080]);
  assert.deepEqual(first.players, [{ id: 1, team: 2, x: .25, y: .5, portrait: 2 }]);
  hero.style.position = '40% 50% 0%';
  live.tick();
  assert.deepEqual(live.messages[1].players, [{ id: 1, team: 2, x: .4, y: .5, portrait: 2 }]);
});

test('keeps positions but suppresses a shortcut when hero identity or portrait order is ambiguous', () => {
  const cards = roster();
  cards[0] = portrait('haze', 960);
  const cases = [cards, roster().slice(1)];
  for (const topbar of cases) {
    const { messages } = run([marker('haze', 1)], topbar);
    assert.equal(messages[0].players[0].portrait, null);
  }
});

test('clears telemetry on leaving observer mode and suppresses player-mode coordinates', () => {
  const live = run([marker('haze', 1)], roster());
  live.hud.classes = [];
  live.tick();
  assert.equal(live.messages[1].state, 'waiting_for_observer');
  assert.equal(live.messages[1].players, undefined);
  assert.equal(run([marker('haze', 1, ['localplayer'])], roster()).messages[0].state, 'waiting_for_observer');
});

test('reads the eight-player roster and learns a marker from an unambiguous spectated pair', () => {
  const bareMarker = marker('haze', 1, ['spectate']);
  bareMarker.children = [];
  const cards = heroes.slice(0, 8).map((hero, i) => portrait(hero, 300 + 60 * i));
  cards[1].classes.push('SpectatorTarget');
  cards[1].children.push(panel('', { classes: ['HeroName'], text: 'Haze' }));
  const live = run([bareMarker], cards);
  assert.equal(live.messages[0].roster.length, 8);
  assert.equal(live.messages[0].players[0].portrait, null);
  live.tick();
  assert.equal(live.messages[1].players[0].portrait, 2);
  bareMarker.classes.pop();
  cards[1].classes.pop();
  live.tick();
  assert.equal(live.messages[2].players[0].portrait, 2);
});

test('emits the game-end roster with player statistics', () => {
  const cards = roster();
  const entry = cards[11];
  const label = (classes, text) => panel('', { classes, text });
  entry.children.push(label(['PlayerName'], 'Observer Test'), label(['HeroName'], 'Holliday'),
    label(['PlayerStat', 'kills'], '14'), label(['PlayerStat', 'deaths'], '3'),
    label(['PlayerStat', 'assists'], '6'), panel('SoulsValue', { text: '55k' }));
  const live = run([marker('nano', 1)], cards);
  live.hud.classes.push('GameStatePostGame');
  live.tick();
  const snapshot = live.messages[1];
  assert.equal(snapshot.state, 'final');
  assert.equal(snapshot.roster.length, 12);
  assert.deepEqual(snapshot.roster[0], {
    player: 'Observer Test', hero: 'Holliday', kills: '14', deaths: '3', assists: '6',
    souls: '55k', point: null, selected: false,
  });
});

test('keeps full 12-player frames below the console line limit', () => {
  const cards = roster();
  const name = 'Имя игрока "пример" [ряд]';
  for (const card of cards) {
    card.children.push(
      panel('', { classes: ['PlayerName'], text: name }),
      panel('', { classes: ['HeroName'], text: 'Динамо' }),
    );
  }
  const live = run(heroes.map((hero,i) => marker(hero, i < 6 ? 1 : 2)), cards);
  assert.ok(live.wire.length > 1);
  assert.ok(live.wire.every(line => Buffer.byteLength(line, 'utf8') <= 1450));
  const snapshot = live.messages[0];
  assert.equal(snapshot.players.length, 12);
  assert.equal(snapshot.roster.length, 12);
  assert.equal(snapshot.roster[0].player, name);
});

test('reads the postgame scoreboard with the match ID and genuine K/D/A', () => {
  const stat = (id, text) => panel(id, {text});
  const team = side => panel(`Team${side}`, {}, [panel('TeamPlayers', {},
    Array.from({length: 6}, (_, i) => panel('', {}, [
      panel('PlayerName', {}, [stat('', `P${side}-${i}`)]),
      stat('KillsValue', String(i)), stat('DeathsValue', '3'), stat('AssistsValue', '7'), stat('SoulsValue', '40k'),
    ])))]);
  const page = panel('', {}, [panel('ScoreboardScreen', {}, [stat('MatchID', 'Матч #100000005'),
    panel('Scoreboard', {}, [team(1), team(2)])])]);
  const {messages} = runContext(page);
  assert.equal(messages[0].match_id, '100000005');
  assert.equal(messages[0].source, 'scoreboard');
  assert.equal(messages[0].roster[0].kills, '0');
  assert.equal(messages[0].roster[7].player, 'P2-1');
  assert.equal(messages[0].roster[7].kills, '1');
});
