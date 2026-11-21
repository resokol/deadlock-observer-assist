'use strict';

import { inventory } from '/hud-inventory.js';

const node = id => document.getElementById(id);
const variant = new URLSearchParams(location.search).get('variant');
const format = value => value ?? '—';
const key = value => String(value ?? '').toLowerCase().replace(/[^a-z0-9]/g, '');
const localizedKey = value => String(value ?? '').normalize('NFKC').trim().toLowerCase();
let atlas;
let gameAtlas;
let latest;
let displayedSelection;
const previewStart = performance.now();
const tables = new Map();

function icon(key, caption, nativeTile, catalog) {
    const art = document.createElement('span');
    art.className = 'art';
    if (caption) {
        art.setAttribute('role', 'img');
        art.setAttribute('aria-label', caption);
    }
    const tile = nativeTile ?? atlas?.positions[key];
    const sheet = nativeTile ? catalog : atlas;
    if (tile) {
        art.classList.add('has-art');
        if (nativeTile) art.style.backgroundImage = 'url("/game-icons/' + catalog.image + '")';
        art.style.backgroundSize = (sheet.columns * 100) + '% ' + (sheet.rows * 100) + '%';
        art.style.backgroundPosition = (100 * tile[0] / Math.max(1, sheet.columns - 1)) + '% ' +
                                       (100 * tile[1] / Math.max(1, sheet.rows - 1)) + '%';
    } else {
        art.textContent = (caption || '—').slice(0, 2).toUpperCase();
    }
    return art;
}

function nativeHero(player, catalog) {
    return player?.heroId ?? catalog?.heroNames[localizedKey(player?.hero)];
}

function playerRow(player, selected, catalog) {
    const row = document.createElement('li');
    if (player.name === selected) row.classList.add('observed');
    const seconds = String(player.respawn ?? '');
    const respawn = /^[1-9][0-9]{0,2}$/.test(seconds) ? seconds + ' с' : null;
    row.title = [player.name, player.hero, respawn ? 'Возрождение через ' + respawn : null].filter(Boolean).join(' · ');
    const tile = catalog?.heroIcons[nativeHero(player, catalog)];
    row.append(icon(catalog ? undefined : atlas?.heroes[key(player.hero)], player.hero, tile, catalog));
    for (const [kind, text] of [
        ['name', player.name || player.hero || '—'],
        ['record', [player.kills, player.deaths, player.assists].map(format).join('/')],
        ['souls', respawn ?? format(player.souls)],
    ]) {
        const cell = document.createElement('span');
        cell.className = kind;
        cell.textContent = text;
        row.append(cell);
    }
    return row;
}

function estimateSouls(players) {
    if (!players || players.length !== 6) return null;
    const souls = players.map(({ souls }) => {
        const text = String(souls ?? '').replace(/<[^>]+>/g, '').trim();
        const thousands = /^(\d+(?:[,.]\d+)?)\s*(?:k|т(?:ыс)?)\.?$/i.exec(text);
        if (thousands) return Number(thousands[1].replace(',', '.')) * 1000;
        return /^\d(?:[\d\s\u202f]*\d)?$/.test(text) ? Number(text.replace(/\s/g, '')) : null;
    });
    if (souls.some(value => value == null)) return null;
    const total = souls.reduce((sum, value) => sum + value, 0);
    return '≈ ' + new Intl.NumberFormat('ru-RU', { maximumFractionDigits: 1 }).format(total / 1000) + ' тыс.';
}

function renderTeam(side, team, name, color, selected, catalog) {
    document.documentElement.style.setProperty('--' + side, color);
    node(side + '-name').textContent = name;
    const worth = node(side + '-worth');
    worth.textContent = format(team?.netWorth || estimateSouls(team?.players));
    worth.title = worth.textContent.startsWith('≈') ? 'Сумма округлённых значений игроков' : 'Души команды';
    const score = node(side + '-kills');
    const kills = team?.players?.map(player => player.kills);
    const playerSum = kills?.length === 6 && kills.every(Number.isInteger)
        ? kills.reduce((sum, count) => sum + count, 0) : null;
    const total = playerSum ?? team?.kills;
    score.hidden = total == null;
    score.textContent = format(total);
    score.setAttribute('aria-label', 'Убийства команды: ' + format(total));
    const roster = node(side + '-roster');
    const signature = JSON.stringify([selected, team?.players, catalog?.fingerprint]);
    if (tables.get(side) !== signature) {
        roster.replaceChildren(...(team?.players ?? []).map(player => playerRow(player, selected, catalog)));
        tables.set(side, signature);
    }
}

function iconKey(slot, kind, hero, slotNumber) {
    if (atlas?.positions[slot.icon]) return slot.icon;
    const name = key(slot.name);
    const source = key((slot.image ?? '').split('/').at(-1)?.split('.')[0]);
    const selected = (name || source) && Object.keys(atlas?.positions ?? {}).find(candidate => {
        if (!candidate.startsWith(kind + '-')) return false;
        const short = key(candidate.slice(kind.length + 1));
        return short === name || source.endsWith(short);
    });
    if (selected) return selected;
    if (kind !== 'ability' || !atlas || slotNumber == null) return undefined;
    const portrait = atlas.heroes[key(hero)];
    return atlas.heroAbilities?.[portrait]?.[slotNumber];
}

function renderSlots(list, slots, kind, elapsed, player, catalog) {
    document.getElementById(kind === 'ability' ? 'abilities' : 'items').hidden = !slots?.length;
    if (!slots?.length) {
        list.replaceChildren();
        return;
    }
    const old = Array.from(list.children);
    const rows = slots.map((slot, index) => {
        if (!slot) {
            if (old[index]?.classList.contains('empty-slot')) return old[index];
            const empty = document.createElement('li');
            empty.className = 'empty-slot';
            empty.setAttribute('aria-label', 'Пустой слот ' + (index + 1));
            return empty;
        }
        const bindingIndex = /^[1-4]$/.test(slot.key || '') ? Number(slot.key) - 1 : null;
        const slotIndex = slot.index ?? (slots.length === 4 ? index : bindingIndex);
        const id = slot.id ?? (kind === 'ability' && slotIndex != null
            ? catalog?.heroSlots[nativeHero(player, catalog)]?.[slotIndex + 1] : undefined)
            ?? catalog?.abilityNames[localizedKey(slot.name)];
        const tile = catalog?.abilityIcons[id];
        const image = tile ? undefined : iconKey(slot, kind, player?.hero, slotIndex);
        const identity = JSON.stringify([id, image, slot.name, slot.key, catalog?.fingerprint]);
        let cell = old[index];
        if (!cell || cell.dataset.identity !== identity) {
            cell = document.createElement('li');
            cell.dataset.identity = identity;
            cell.title = slot.name || '';
            const artwork = icon(image, slot.name || slot.key, tile, catalog);
            const binding = document.createElement('span');
            binding.className = 'binding';
            binding.textContent = slot.key || '';
            const timer = document.createElement('span');
            timer.className = 'cooldown';
            cell.append(artwork, binding, timer);
        }
        const cooldown = typeof slot.cooldown === 'number' ? Math.max(0, slot.cooldown - elapsed) : null;
        cell.classList.toggle('recharging', cooldown > 0);
        const clock = cell.lastElementChild;
        clock.textContent = cooldown > 0 ? (cooldown < 3 ? cooldown.toFixed(1).replace('.', ',') :
                            String(Math.ceil(cooldown))) : '';
        clock.hidden = !clock.textContent;
        return cell;
    });
    if (rows.some((row, index) => row !== old[index]) || rows.length !== old.length) list.replaceChildren(...rows);
}

function bySlot(reported, equipped, first) {
    const ids = new Map();
    for (const entry of equipped) {
        if (entry.slot < first || entry.slot > first + 3) continue;
        const index = entry.slot - first;
        if (!ids.has(index)) ids.set(index, new Set());
        ids.get(index).add(entry.id);
    }
    return Array.from(ids).sort(([left], [right]) => left - right).flatMap(([index, entries]) => {
        if (entries.size !== 1) return [];
        const id = entries.values().next().value;
        const visible = reported?.length === 4 ? reported[index] : null;
        return [{ ...visible, index, id }];
    });
}

function renderLoadout(selected, preview, player, catalog) {
    const elapsed = preview ? ((performance.now() - previewStart) / 1000) % 32 : 0;
    let abilities = selected.abilitySlots;
    if (!preview && catalog && Array.isArray(selected.loadout)) {
        const signatures = bySlot(abilities, selected.loadout, 0);
        if (signatures.length) abilities = signatures;
    }
    renderSlots(node('ability-slots'), abilities, 'ability', elapsed, player, catalog);
    renderSlots(node('item-slots'), inventory(selected.itemSlots, preview ? null : selected.loadout, catalog),
                'item', elapsed, undefined, catalog);
}

function renderPlayer(selected, teams, preview, catalog, selection) {
    const player = teams.flatMap(team => team.players ?? []).find(p => p.name === selected.player);
    node('player-name').textContent = selected.player;
    node('hero-name').textContent = player?.hero ?? '';
    node('health-value').textContent = format(selected.hp) + ' / ' + format(selected.maxHp) + ' HP';
    node('regen').textContent = selected.regen ?? '';
    const max = Number(selected.maxHp);
    const hp = Math.max(0, Math.min(max, Number(selected.hp)));
    node('health-bar').setAttribute('aria-valuemax', max);
    node('health-bar').setAttribute('aria-valuenow', hp);
    const width = (max > 0 ? hp * 100 / max : 0) + '%';
    const bar = node('health-fill');
    const identity = JSON.stringify([selection, selected.player, preview]);
    if (displayedSelection !== identity) {
        // Commit the new player's HP before re-enabling animation for damage and healing.
        bar.style.transition = 'none';
        bar.style.width = width;
        bar.getBoundingClientRect();
        bar.style.removeProperty('transition');
        displayedSelection = identity;
    } else if (bar.style.width !== width) {
        bar.style.width = width;
    }
    renderLoadout(selected, preview, player, catalog);
}

function render({ telemetry, settings, preview }) {
    node('hud').hidden = !telemetry;
    if (!telemetry) {
        displayedSelection = undefined;
        return;
    }
    const teams = telemetry.teams ?? [];
    const left = teams.find(team => team.side === 2);
    const right = teams.find(team => team.side === 3);
    const selected = telemetry.selected;
    const catalog = preview ? undefined : gameAtlas;
    node('preview').hidden = !preview;
    node('scoreboard').hidden = variant === 'player';
    node('rosters').hidden = settings.showRoster === false;
    const clock = node('clock');
    if (clock.textContent !== format(telemetry.gameClock)) clock.textContent = format(telemetry.gameClock);
    if (variant !== 'player') {
        renderTeam('left', left, settings.leftName ?? '', settings.leftColor ?? '#f5b868', selected?.player, catalog);
        renderTeam('right', right, settings.rightName ?? '', settings.rightColor ?? '#81c6ed', selected?.player, catalog);
    }
    const showPlayer = variant !== 'scoreboard' && (variant === 'player' || settings.showPlayer !== false);
    node('player').hidden = !selected?.player || !showPlayer;
    if (!node('player').hidden) renderPlayer(selected, teams, preview, catalog, telemetry.selection);
}

async function loadGameArt() {
    try {
        const response = await fetch('/game-icons/catalog.json');
        if (!response.ok) return;
        const catalog = await response.json();
        if (!/^icons-[0-9a-f]{16}\.webp$/.test(catalog.image) || catalog.image === gameAtlas?.image) return;
        gameAtlas = { ...catalog, itemIds: new Set(catalog.items) };
        tables.clear();
        if (latest && !latest.preview) render(latest);
    } catch {}
}
loadGameArt();
setInterval(loadGameArt, 10000);

fetch('icons.json').then(response => response.ok ? response.json() : null).then(icons => {
    if (!icons) return;
    atlas = icons;
    tables.clear();
    for (const id of ['ability-slots', 'item-slots']) node(id).replaceChildren();
    if (latest) render(latest);
}).catch(() => {});

window.DeadlockHUD.subscribe(state => {
    latest = state;
    render(state);
});
setInterval(() => {
    if (latest?.preview && latest.telemetry?.selected && !node('player').hidden) {
        renderLoadout(latest.telemetry.selected, true);
    }
}, 150);
