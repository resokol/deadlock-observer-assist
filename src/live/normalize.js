'use strict';

const record = value => value !== null && typeof value === 'object' && !Array.isArray(value);
const obj = value => record(value) ? value : {};
const str = value => ['string', 'number'].includes(typeof value) ? String(value).slice(0, 160) : '';
function num(value) {
  if (typeof value !== 'number' && !(typeof value === 'string' && value.trim())) return null;
  const number = Number(value);
  return Number.isFinite(number) ? number : null;
}

function csPlayer(player, key) {
  const state = obj(player.state);
  const stats = obj(player.match_stats);
  const weapons = Object.values(obj(player.weapons)).filter(record);
  const active = weapons.find(w => w.state === 'active');
  return {
    id: str(player.steamid) || key, name: str(player.name) || key, team: str(player.team),
    health: num(state.health), maxHealth: 100, armor: num(state.armor), money: num(state.money),
    alive: num(state.health) === null ? null : Number(state.health) > 0,
    kills: num(stats.kills), deaths: num(stats.deaths), assists: num(stats.assists),
    weapon: str(active?.name), hero: '', level: null, networth: null,
    items: weapons.slice(0, 24).map(w => str(w.name)).filter(Boolean),
    observerSlot: num(player.observer_slot), lastHits: null, denies: null, mana: null, maxMana: null,
  };
}

function cs2(body) {
  const map = obj(body.map);
  const round = obj(body.round);
  const focus = obj(body.player);
  const all = Object.entries(obj(body.allplayers)).filter(([, p]) => record(p));
  const players = all.length ? all.slice(0, 64).map(([key, p]) => csPlayer(p, key)) :
    focus.steamid || focus.name ? [csPlayer(focus, 'local')] : [];
  return {
    phase: str(round.phase || map.phase), clock: num(body.phase_countdowns?.phase_ends_in),
    score: [num(map.team_ct?.score) ?? 0, num(map.team_t?.score) ?? 0],
    round: num(map.round) === null ? null : Number(map.round) + 1,
    map: str(map.name), bomb: str(body.bomb?.state || round.bomb), matchId: str(map.matchid),
    focusId: str(focus.steamid) || null, players,
  };
}

function dotaTeam(value) {
  const names = { radiant: 'Radiant', dire: 'Dire', team2: 'Radiant', team3: 'Dire', 2: 'Radiant', 3: 'Dire' };
  return Object.hasOwn(names, str(value).toLowerCase()) ? names[str(value).toLowerCase()] : '';
}

function dotaPlayer(p, h, bag, spells, team, key) {
  const id = str(p.steamid);
  const inventory = Object.entries(bag)
    .filter(([slot, item]) => /^(slot|neutral|teleport)\d+$/.test(slot) && record(item) && item.name && item.name !== 'empty')
    .slice(0, 24).map(([slot, item]) => ({
      slot, name: str(item.name), charges: num(item.charges), cooldown: num(item.cooldown),
      canCast: typeof item.can_cast === 'boolean' ? item.can_cast : null,
    }));
  const abilities = Object.entries(spells)
    .filter(([slot, spell]) => /^ability\d+$/.test(slot) && record(spell) && spell.name)
    .slice(0, 32).map(([slot, spell]) => ({
      slot, name: str(spell.name), level: num(spell.level), cooldown: num(spell.cooldown),
      canCast: typeof spell.can_cast === 'boolean' ? spell.can_cast : null, ultimate: spell.ultimate === true,
    }));
  return {
    id: id && id !== '0' ? id : key, name: str(p.pro_name || p.name || h.name) || key, team: dotaTeam(p.team_name) || team,
    health: num(h.health), maxHealth: num(h.max_health), mana: num(h.mana), maxMana: num(h.max_mana),
    alive: typeof h.alive === 'boolean' ? h.alive : num(h.health) === null ? null : Number(h.health) > 0,
    kills: num(p.kills), deaths: num(p.deaths), assists: num(p.assists), money: num(p.gold),
    weapon: '', armor: null, hero: str(h.name), level: num(h.level), networth: num(p.net_worth ?? p.networth),
    items: inventory.map(item => item.name), inventory, abilities, observerSlot: num(p.player_slot),
    lastHits: num(p.last_hits), denies: num(p.denies),
  };
}

function dota2(body) {
  const map = obj(body.map);
  const roster = obj(body.player);
  const players = [];
  let focusId = null;
  if (roster.team2 || roster.team3 || body.hero?.team2 || body.hero?.team3) {
    for (const team of ['team2', 'team3']) {
      const keys = new Set([...Object.keys(obj(roster[team])), ...Object.keys(obj(body.hero?.[team]))]);
      for (const key of [...keys].filter(k => /^player\d{1,2}$/.test(k)).slice(0, 24)) {
        const hero = body.hero?.[team]?.[key];
        const player = roster[team]?.[key];
        if (!record(player) && !record(hero)) continue;
        const entry = dotaPlayer(obj(player), obj(hero), obj(body.items?.[team]?.[key]),
          obj(body.abilities?.[team]?.[key]), dotaTeam(team), team + '/' + key);
        players.push(entry);
        if (hero?.selected_unit === true) focusId = entry.id;
      }
    }
  } else if (roster.name || roster.steamid || body.hero?.name) {
    const player = dotaPlayer(roster, obj(body.hero), obj(body.items), obj(body.abilities), '', 'local');
    players.push(player);
    focusId = player.id;
  }
  return {
    phase: str(map.game_state), clock: num(map.clock_time ?? map.game_time),
    score: [num(map.radiant_score) ?? 0, num(map.dire_score) ?? 0],
    round: null, map: str(map.name), matchId: str(map.matchid), bomb: '', focusId, players,
  };
}

function normalize(game, body, receivedAt = Date.now()) {
  return { game, receivedAt, ...(game === 'cs2' ? cs2(body) : dota2(body)) };
}

module.exports = { normalize };
