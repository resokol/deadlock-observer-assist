(function () {
  'use strict';

  const context = $.GetContextPanel();
  const prefix = '[ObserverTelemetry] ';
  const session = Date.now().toString(36) + '-' + Math.random().toString(36).slice(2, 10);
  const markerIds = new WeakMap();
  const observedPortraits = new Map();
  const position = /^\s*(-?\d+(?:\.\d+)?)%\s+(-?\d+(?:\.\d+)?)%(?:\s+-?\d+(?:\.\d+)?%)?\s*$/;
  let nextId = 1;
  let sequence = 0;
  let previousState = null;
  let previousFinal = '';
  let pendingPair = null;
  let minimap = null;
  let hud = null;
  for (let panel = context; panel; panel = panel.GetParent()) {
    if (panel.id === 'hud_minimap') minimap = panel;
    if (panel.id === 'Hud') { hud = panel; break; }
  }

  function emit(state, details) {
    if (state === 'final') {
      const snapshot = JSON.stringify(details);
      if (snapshot === previousFinal) return;
      previousFinal = snapshot;
    } else if (state !== 'sample' && state === previousState) return;
    previousState = state;
    const payload = JSON.stringify({ version: 1, session, state, time: Date.now(), ...details })
      .replace(/[^\x20-\x7e]/g, char => '\\u' + char.charCodeAt(0).toString(16).padStart(4, '0'))
      .replaceAll('[PanoramaScript] [ObserverTelemetry] ', '\\u005bPanoramaScript] \\u005bObserverTelemetry] ');
    if (payload.length <= 1350) {
      $.Msg(prefix + payload);
      return;
    }
    // The game can truncate a console entry before it reaches console.log.
    const partSize = 650;
    const total = Math.ceil(payload.length / partSize);
    const frameNumber = ++sequence;
    for (let index = 0; index < total; index++) {
      const part = payload.slice(index * partSize, (index + 1) * partSize);
      $.Msg(prefix + JSON.stringify({ version: 2, session, sequence: frameNumber, index, total, part }));
    }
  }

  function visible(panel) {
    return panel && panel.visible !== false && (typeof panel.IsVisible !== 'function' || panel.IsVisible());
  }

  function offset(panel, ancestor) {
    let x = 0, y = 0;
    for (; panel && panel !== ancestor; panel = panel.GetParent()) {
      if (![panel.actualxoffset, panel.actualyoffset].every(Number.isFinite)) return null;
      x += panel.actualxoffset;
      y += panel.actualyoffset;
    }
    return panel === ancestor ? [x, y] : null;
  }

  function mapBounds(map) {
    const origin = offset(map, hud);
    const w = hud.actuallayoutwidth, h = hud.actuallayoutheight;
    const mw = map.actuallayoutwidth, mh = map.actuallayoutheight;
    if (!origin || ![w, h, mw, mh].every(value => Number.isFinite(value) && value > 0)) return null;
    const [x, y] = origin;
    if (x < -1 || y < -1 || x + mw > w + 1 || y + mh > h + 1) return null;
    return [Math.max(0, x) / w, Math.max(0, y) / h, Math.min(mw, w - x) / w, Math.min(mh, h - y) / h];
  }

  function getSlot(panel) {
    if (typeof panel.GetAttributeInt !== 'function') return null;
    const value = panel.GetAttributeInt('player_slot', -1);
    return Number.isInteger(value) && value >= 0 && value < 32 ? value : null;
  }

  function heroClass(panel) {
    if (!panel || typeof panel.GetClasses !== 'function') return null;
    const classes = panel.GetClasses();
    if (!Array.isArray(classes)) return null;
    const heroes = classes.filter(name => /^hero_[a-z0-9]+$/.test(name));
    return heroes.length === 1 ? heroes[0].slice(5) : null;
  }

  function heroImage(panel) {
    if (!panel) return null;
    const candidates = [panel.src, panel.GetAttributeString?.('src', '')];
    for (const read of ['GetImage', 'GetImagePath']) {
      if (typeof panel[read] === 'function') {
        try { candidates.push(panel[read]()); } catch (_) { /* Optional API on image panels. */ }
      }
    }
    for (const value of candidates) {
      if (typeof value !== 'string') continue;
      const match = /\/heroes\/([a-z0-9]+)_mm[._]/i.exec(value);
      if (match) return match[1].toLowerCase();
    }
    return null;
  }

  function normalizeName(value) {
    return typeof value === 'string' && !value.trim().startsWith('#') ? value.trim().toLowerCase() : '';
  }

  function limitText(value, limit) {
    return typeof value === 'string' ? [...value].slice(0, limit).join('') : '';
  }

  function childText(panel, id, limit = 24) {
    return limitText(panel?.FindChildTraverse(id)?.text, limit).trim();
  }

  function userName(panel) {
    const name = panel.FindChildTraverse('PlayerName');
    const queue = name ? [name] : [];
    while (queue.length) {
      const candidate = queue.shift();
      const text = limitText(candidate.text, 80).trim();
      if (text && !text.startsWith('#') && !text.startsWith('{')) return text;
      queue.push(...candidate.Children());
    }
    return '';
  }

  function readPostgame() {
    const screen = context.FindChildTraverse('ScoreboardScreen');
    const match = /\b[0-9]{6,20}\b/.exec(childText(screen, 'MatchID', 80));
    const board = screen?.FindChildTraverse('Scoreboard');
    if (!match || !board || !visible(context)) return;
    const teams = [];
    for (const side of [1, 2]) {
      const cards = context.FindChildTraverse(`Team${side}Screen`)
        ?.FindChildTraverse('TeamPlayers')?.Children() || [];
      const heroes = new Map(cards.map(card => [normalizeName(userName(card)),
        limitText(card.FindChildrenWithClassTraverse('HeroName')[0]?.text, 80)]));
      const team = board.FindChildTraverse(`Team${side}`)?.FindChildTraverse('TeamPlayers')?.Children() || [];
      teams.push(team.map(row => {
        const player = userName(row);
        return {
          player, hero: heroes.get(normalizeName(player)) || '',
          kills: childText(row, 'KillsValue'), deaths: childText(row, 'DeathsValue'),
          assists: childText(row, 'AssistsValue'), souls: childText(row, 'SoulsValue'),
        };
      }));
    }
    if (![4, 6].includes(teams[0].length) || teams[0].length !== teams[1].length) return;
    const roster = teams.flat();
    if (roster.some(row => !row.player || !/\d/.test(row.souls) ||
        ![row.kills, row.deaths, row.assists].every(value => /^\d+$/.test(value)))) return;
    emit('final', { source: 'scoreboard', match_id: match[0], roster });
  }

  function findCards(topbar) {
    const cards = [];
    const queue = [topbar];
    while (queue.length && cards.length <= 12) {
      const panel = queue.pop();
      if (!visible(panel)) continue;
      const children = panel.Children();
      if (panel.paneltype === 'CitadelHudTopBarPlayer' || children.some(child => child.id === 'SpectatePlayerButtonPanel')) {
        cards.push(panel);
      } else {
        queue.push(...children);
      }
    }
    return cards;
  }

  function readRoster() {
    const topbar = hud.FindChildTraverse('TopBar');
    if (!visible(topbar)) return [];
    const cards = findCards(topbar);
    const entries = cards.map(card => {
      const heroArea = card.FindChildTraverse('HeroImageArea');
      const label = (name, classes = []) => card.FindChildrenWithClassTraverse?.(name)
        ?.find(panel => classes.every(value => panel.BHasClass(value)))?.text;
      const screen = heroArea && offset(heroArea, hud);
      const hero = heroClass(card) || heroClass(card.FindChildTraverse('HeroBadge'));
      const heroName = label('HeroName');
      const width = heroArea?.actuallayoutwidth, height = heroArea?.actuallayoutheight;
      const point = screen && width > 0 && height > 0
        ? [(screen[0] + width / 2) / hud.actuallayoutwidth, (screen[1] + height / 2) / hud.actuallayoutheight] : null;
      return {
        x: screen?.[0], hero, name: normalizeName(heroName), slot: getSlot(card), panel: card,
        stats: {
          player: limitText(label('PlayerName'), 80), hero: limitText(heroName, 80),
          kills: limitText(label('PlayerStat', ['kills']), 24), deaths: limitText(label('PlayerStat', ['deaths']), 24),
          assists: limitText(label('PlayerStat', ['assists']), 24), souls: limitText(card.FindChildTraverse('SoulsValue')?.text, 24),
          point, selected: card.BHasClass('SpectatorTarget'),
        },
      };
    });
    const expected = hud.BHasClass('gamemode_streetbrawl') ? 8 : 12;
    if (entries.length !== expected || entries.some(entry => !Number.isFinite(entry.x))) return [];
    entries.sort((a, b) => a.x - b.x);
    if (entries.some((entry, index) => index > 0 && entry.x - entries[index - 1].x < 4)) return [];
    return entries;
  }

  function matchPortrait(roster, slot, hero) {
    const names = new Set();
    if (hero && typeof $.Localize === 'function') {
      for (const token of ['#citadel_hero_' + hero, '#Citadel_HeroName_' + hero]) {
        const name = normalizeName($.Localize(token));
        if (name) names.add(name);
      }
    }
    const bySlot = roster.filter(card => slot !== null && card.slot === slot);
    const byHero = roster.filter(card => hero && (card.hero === hero || names.has(card.name)));
    if (bySlot.length > 1 || byHero.length > 1) return null;
    if (bySlot.length && byHero.length && bySlot[0] !== byHero[0]) return null;
    if (bySlot.length && hero && bySlot[0].hero && bySlot[0].hero !== hero) return null;
    const entry = bySlot[0] || byHero[0];
    return entry ? roster.indexOf(entry) + 1 : null;
  }

  function readSample() {
    if (!hud || !hud.BHasClass('spec_mode')) {
      observedPortraits.clear();
      pendingPair = null;
      return emit('waiting_for_observer');
    }
    const map = minimap || hud.FindChildTraverse('hud_minimap');
    const markers = map ? map.Children().filter(panel => panel.BHasClass('player') && panel.BHasClass('map_button')) : [];
    if (markers.some(panel => panel.BHasClass('localplayer') && !panel.BHasClass('spectate'))) {
      observedPortraits.clear();
      pendingPair = null;
      return emit('waiting_for_observer');
    }
    const roster = readRoster();
    if (hud.BHasClass('GameStatePostGame') || hud.BHasClass('GameStatePostGamePlayOfTheGame')) {
      if (roster.length) emit('final', { roster: roster.map(entry => entry.stats) });
      else emit('waiting_for_final_stats');
      return;
    }
    if (['ShowEscapeMenu', 'HudHidden', 'HudTakeoverEnabled', 'wants_scoreboard'].some(name => hud.BHasClass(name))) {
      return emit('hud_hidden');
    }
    if (!visible(map)) return emit('waiting_for_minimap');
    if (!markers.length) return emit('waiting_for_markers');
    let identifiable = 0;
    const players = [];
    const selected = [];
    for (const panel of markers) {
      if (!visible(panel) || !panel.BHasClass('active') || panel.BHasClass('PlayerDead')) continue;
      const team1 = panel.BHasClass('team1');
      if (team1 === panel.BHasClass('team2')) continue;
      const match = position.exec(panel.style?.position ?? '');
      if (!match) continue;
      const x = Number(match[1]) / 100, y = Number(match[2]) / 100;
      if (!(x >= 0 && x <= 1 && y >= 0 && y <= 1)) continue;
      if (!markerIds.has(panel)) markerIds.set(panel, nextId++);
      const slot = getSlot(panel);
      const hero = heroClass(panel) || heroImage(panel.FindChildTraverse('MainImage'));
      if (slot !== null || hero) identifiable++;
      const id = markerIds.get(panel);
      const direct = matchPortrait(roster, slot, hero);
      const previous = observedPortraits.get(id);
      const remembered = previous ? roster.findIndex(entry => entry.panel === previous) + 1 : 0;
      const player = { id, team: team1 ? 1 : 2, x, y, portrait: direct || remembered || null };
      players.push(player);
      if (panel.BHasClass('spectate')) selected.push(player);
    }
    const selectedCards = roster.filter(entry => entry.stats.selected);
    if (selected.length === 1 && selectedCards.length === 1) {
      const player = selected[0], card = selectedCards[0];
      const portrait = roster.indexOf(card) + 1;
      if (pendingPair?.id === player.id && pendingPair.panel === card.panel) {
        for (const [id, other] of observedPortraits) {
          if (other === card.panel && id !== player.id) observedPortraits.delete(id);
        }
        if (!player.portrait || player.portrait === portrait) {
          observedPortraits.set(player.id, card.panel);
          player.portrait = portrait;
        } else {
          observedPortraits.delete(player.id);
          player.portrait = null;
        }
      }
      pendingPair = { id: player.id, panel: card.panel };
    } else {
      pendingPair = null;
    }
    const reused = new Set(players.filter(player => players.some(other =>
      other !== player && other.portrait === player.portrait)).map(player => player.portrait));
    for (const player of players) {
      if (reused.has(player.portrait)) player.portrait = null;
    }
    emit('sample', { map: mapBounds(map), players, roster: roster.map(entry => entry.stats),
      identifiable, selectedMarkers: selected.length });
  }

  function poll() {
    if (!context || (typeof context.IsValid === 'function' && !context.IsValid())) return;
    try {
      if (hud) readSample();
      else readPostgame();
    } catch (_) {
      if (hud) emit('hud_error');
    }
    $.Schedule(0.25, poll);
  }

  poll();
})();
