'use strict';

function normalizeDeadlock(packet) {
  const snapshot = {game:'deadlock', players:[], focusId:null, focusAliases:[], live:false};
  if (packet?.version !== 1 || !['live','waiting'].includes(packet.status)) {
    throw new Error('HUD Manager вернул неизвестный формат матча.');
  }
  if (packet.status === 'waiting') return snapshot;
  const slots = packet.panorama_slots;
  const names = Array.from({length:12}, (_, index) => slots?.[index + 1]);
  if (names.some(name => typeof name !== 'string' || !name.trim())) return snapshot;
  const normalize = name => name.trim().normalize('NFC').toLowerCase();
  const normalized = names.map(normalize);
  const roster = packet.panorama_roster;
  const rosterMatches = packet.panorama_match_id != null &&
    String(roster?.matchId) === String(packet.panorama_match_id);
  const accounts = new Map();
  if (rosterMatches && Array.isArray(roster.teams)) {
    for (const team of roster.teams) {
      for (const p of Array.isArray(team?.players) ? team.players : []) {
        if (typeof p?.name !== 'string' || !/^[1-9]\d{0,9}$/.test(String(p.accountId))) continue;
        accounts.set(normalize(p.name), String(p.accountId));
      }
    }
  }
  snapshot.players = names.map((name, index) => {
    const key = normalized[index];
    const unique = normalized.indexOf(key) === normalized.lastIndexOf(key);
    const slot = 'slot:' + (index + 1);
    const byName = 'name:' + key;
    const id = unique ? accounts.get(key) || byName : slot;
    const aliases = unique ? [byName, slot] : [slot];
    return {name, id, aliases};
  });
  const slot = packet.panorama_observed_slot;
  const observed = Number.isInteger(slot) && snapshot.players[slot - 1];
  snapshot.focusId = observed?.id ?? null;
  snapshot.focusAliases = observed?.aliases ?? [];
  snapshot.live = true;
  return snapshot;
}

module.exports = {normalizeDeadlock};
