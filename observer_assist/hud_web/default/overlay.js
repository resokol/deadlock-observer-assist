'use strict';

import { inventory, createInventoryTracker, itemId } from '/hud-inventory.js';
import { setRejuvenatorBadge } from '/hud-mid-boss.js';
import { fadeVisibility } from '/hud-observer-fade.js';
import { renderMatchExtras } from '/hud-match-extras.js';
import { renderPlayerEffects } from '/hud-player-effects.js';
import { createPurchaseNotice, selectedRosterMember, createClaimWindow, createObservedReading, riftWarningState } from '/hud/packages/deadlock-default/signals.js';
import { ACTIVE_KEYS, createAmmoReading, englishItemName, eventParticipant, heroPortraitState, meter, purchaseOrder, createEventChronology, recentPlayerPurchases,
    recentPurchases, seriesScore, splitInventory } from './signals.js';

const node = id => document.getElementById(id);
const variant = new URLSearchParams(location.search).get('variant');
const format = value => value ?? '—';
const key = value => String(value ?? '').toLowerCase().replace(/[^a-z0-9]/g, '');
const localizedKey = value => String(value ?? '').normalize('NFKC').trim().toLowerCase();
let atlas;
let gameAtlas;
let artRevision = 0;
let artLoading = false;
let battleAssets;
let latest;
let displayedSelection;
let healthSample;
let healthLossTimer;
let purchaseTimer;
let purchaseMatch, purchaseClock;
let eventSignature;
let historySignature;
let fixedPlayerLayout = false;
const observePurchase = createPurchaseNotice();
const observeClaims = createClaimWindow();
const orderFeed = createEventChronology();
const insecureReading = createObservedReading();
const bagSlotsSeen = new Map();
const trackInventory = createInventoryTracker();
const previewStart = performance.now();
const tables = new Map();
const quantity = new Intl.NumberFormat('ru-RU', { maximumFractionDigits: 1 });
const ammoReading = createAmmoReading();

function element(tag, className, text = '') {
    const value = document.createElement(tag);
    value.className = className;
    if (text) value.textContent = text;
    return value;
}

function icon(key, caption, nativeTile, catalog, imageUrl) {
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
        if (nativeTile) art.style.backgroundImage = 'url("' + (imageUrl ?? '/game-icons/' + catalog.image) + '")';
        art.style.backgroundSize = (sheet.columns * 100) + '% ' + (sheet.rows * 100) + '%';
        art.style.backgroundPosition = (100 * tile[0] / Math.max(1, sheet.columns - 1)) + '% ' +
                                       (100 * tile[1] / Math.max(1, sheet.rows - 1)) + '%';
    } else {
        art.textContent = /^#\d+$/.test(caption || '') ? caption.slice(-4) : (caption || '—').slice(0, 2).toUpperCase();
    }
    return art;
}

function nativeHero(player, catalog) {
    return player?.heroId ?? catalog?.heroNames[localizedKey(player?.hero)];
}

function portrait(player, catalog, state = 'normal') {
    const sheet = state === 'critical' ? battleAssets : state === 'gloat' ? battleAssets?.gloat : null;
    const alternate = sheet?.heroIcons[nativeHero(player, catalog)] ??
        sheet?.heroIcons[battleAssets.heroNames[localizedKey(player.hero)]];
    if (alternate) {
        const art = icon(undefined, player.hero, alternate, sheet, state + '-heroes.webp');
        art.classList.add(state + '-art');
        return art;
    }
    const tile = catalog?.heroIcons[nativeHero(player, catalog)];
    return icon(atlas?.heroes[key(player.hero)], player.hero, tile, catalog);
}

function paintRejuvenator(art, state) {
    setRejuvenatorBadge(art, state);
    // Installed managers can still serve the older translation of the badge.
    const badge = art.querySelector(':scope > .hud-rejuvenator');
    const label = state === 'ready' ? 'Rejuvenator готов' : 'Rejuvenator израсходован';
    if (badge && badge.title !== label) {
        badge.title = label;
        badge.setAttribute('aria-label', label);
    }
}

function healthPercent(player) {
    return (meter(player.hpPercent, 100) ?? meter(player.hp, player.maxHp))?.percent;
}

function urnIcon(catalog) {
    if (!catalog?.artReady || !catalog.urnIcon) return null;
    const glyph = icon(undefined, '', catalog.urnIcon, catalog);
    glyph.classList.add('urn-glyph');
    glyph.setAttribute('aria-hidden', 'true');
    return glyph;
}

function paintUrnCarrier(frame, carrying, catalog) {
    const current = frame.querySelector(':scope > .urn-carrier');
    if (carrying !== true) { current?.remove(); return; }
    const key = catalog?.artReady && catalog.urnIcon ? catalog.image : '';
    if (current?.dataset.sheet === key) return;
    const glyph = urnIcon(catalog);
    const badge = element('span', 'urn-carrier', glyph ? '' : 'Урна');
    badge.dataset.sheet = key;
    badge.setAttribute('role', 'img');
    badge.setAttribute('aria-label', 'Урна');
    if (glyph) badge.append(glyph);
    current?.remove();
    frame.append(badge);
}

function rosterHealth(player, respawn, observedHealth) {
    const percent = fixedPlayerLayout && respawn ? 0 : observedHealth ?? healthPercent(player);
    if (percent === undefined && !fixedPlayerLayout) return null;
    const bar = element('span', 'roster-hp');
    if (percent === undefined) {
        bar.dataset.health = 'unknown';
        bar.title = 'Здоровье: нет данных';
        bar.setAttribute('role', 'img');
        bar.setAttribute('aria-label', bar.title);
        return bar;
    }
    bar.setAttribute('role', 'meter');
    bar.setAttribute('aria-label', 'Здоровье');
    bar.setAttribute('aria-valuemin', '0');
    bar.setAttribute('aria-valuemax', '100');
    bar.setAttribute('aria-valuenow', String(Math.round(percent)));
    bar.style.setProperty('--hp', percent + '%');
    bar.classList.toggle('critical', percent <= 25);
    return bar;
}

function rosterUltimate(ultimate) {
    if (!ultimate) return null;
    const { ready, unlocked, cooldown, level } = ultimate;
    if (typeof ready !== 'boolean' && typeof unlocked !== 'boolean' && !Number.isFinite(cooldown) &&
            !Number.isInteger(level)) return null;
    const locked = unlocked === false || level === 0;
    const available = !locked && ready === true;
    const remaining = !locked && !available && Number.isFinite(cooldown) && cooldown > 0 ? Math.ceil(cooldown) : null;
    const state = locked ? 'не изучена' : available ? 'готова' : remaining ? remaining + ' с' :
        ready === false ? 'недоступна' : 'изучена';
    const indicator = element('span', 'roster-ultimate', remaining ? String(remaining) : '');
    if (remaining && ultimate.estimated) indicator.textContent = '≈' + indicator.textContent;
    indicator.dataset.state = locked ? 'locked' : available ? 'ready' : 'waiting';
    indicator.setAttribute('role', 'img');
    indicator.setAttribute('aria-label', 'Ультимативная способность: ' + state);
    indicator.title = 'Ультимативная способность: ' + state;
    return indicator;
}

function playerRow(player, selected, catalog, observedHealth) {
    const row = document.createElement('li');
    const observed = player.name === selected?.player;
    if (observed) row.classList.add('observed');
    const seconds = String(player.respawn ?? '');
    const respawn = /^[1-9][0-9]{0,2}$/.test(seconds) ? seconds : null;
    row.title = [player.displayName || player.name, player.hero, respawn && 'Возрождение через ' + respawn + ' с',
                 player.invisible === true && 'Невидимость'].filter(Boolean).join(' · ');
    const frame = element('div', 'roster-portrait');
    const state = fixedPlayerLayout ? heroPortraitState(player, observed ? selected : undefined) : 'normal';
    frame.toggleAttribute('data-critical-portrait', state === 'critical');
    const art = portrait(player, catalog, state);
    frame.append(art);
    paintUrnCarrier(frame, player.carryingUrn, catalog);
    paintRejuvenator(fixedPlayerLayout ? frame : art, player.rejuvenator);
    if (respawn) {
        const timer = element('span', 'roster-respawn', respawn);
        timer.setAttribute('aria-label', 'Возрождение через ' + respawn + ' с');
        frame.append(timer);
        row.classList.add('is-respawning');
    }
    if (player.invisible === true) {
        const stealth = element('span', 'stealth');
        stealth.setAttribute('role', 'img');
        stealth.setAttribute('aria-label', 'Невидимость');
        frame.append(stealth);
        row.classList.add('is-invisible');
    }
    row.append(frame);
    const health = rosterHealth(player, respawn, observed ? observedHealth : undefined);
    const ultimate = rosterUltimate(player.ultimate);
    if (health || (!fixedPlayerLayout && ultimate)) {
        const status = element('div', 'roster-status');
        if (health) status.append(health);
        if (!fixedPlayerLayout && ultimate) status.append(ultimate);
        row.append(status);
    }
    for (const [kind, text] of [
        ['name', player.displayName || player.name || player.hero || '—'],
        ['record', [player.kills, player.deaths, player.assists].map(format).join('/')],
    ]) {
        const label = element('span', kind, text);
        if (kind === 'name') label.dataset.nicknameScale = String(nicknamePercent(player.nicknameScale));
        row.append(label);
    }
    if (fixedPlayerLayout && ultimate) row.append(ultimate);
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

function renderNameScales(settings) {
    // Clamp once for all first-party HUDs. Legacy packages retain 100% defaults.
    for (const [field, variable] of [['rosterNameScale', 'roster'], ['selectedNameScale', 'selected'], ['teamNameScale', 'team']]) {
        const value = settings[field];
        const percent = Number.isFinite(value) ? Math.max(50, Math.min(150, value)) : 100;
        document.documentElement.style.setProperty('--' + variable + '-name-scale', String(percent / 100));
    }
    const logoScale = Number.isFinite(settings.teamLogoScale) ? Math.max(50, Math.min(180, settings.teamLogoScale)) : 100;
    document.documentElement.style.setProperty('--team-logo-scale', String(logoScale / 100));
}

// Invalid or missing per-player preferences retain the HUD default.
function nicknamePercent(value) {
    return Number.isInteger(value) && value >= 60 && value <= 150 ? value : 100;
}

// Fit labels into their actual slots rather than sacrificing whole nicknames
// to a fixed single-line width. The chosen text scale remains the upper limit.
const nicknameMeasure = document.createElement('canvas').getContext('2d');
let nicknameFits = new WeakMap();
const nameSizeCache = new Map();

function applyNameFit(name, result) {
    name.classList.toggle('wrap-name', result.wrap);
    if (result.size !== null) name.style.fontSize = result.size + 'px';
    else name.style.removeProperty('font-size');
}
function rememberNameFit(name, signature, result) {
    // Roster elements may be recreated by each telemetry frame. Reuse
    // measurements for the same name, width and requested text scale.
    if (nameSizeCache.size >= 256) nameSizeCache.delete(nameSizeCache.keys().next().value);
    nameSizeCache.set(signature, result);
    applyNameFit(name, result);
}

function nameSpace(name, kind) {
    const parent = name.parentElement;
    const layout = getComputedStyle(parent);
    let width = parent.clientWidth - parseFloat(layout.paddingLeft || 0) - parseFloat(layout.paddingRight || 0);
    if (layout.display.includes('flex')) {
        const siblings = [...parent.children].filter(child => child !== name && child.getClientRects().length &&
            getComputedStyle(child).position !== 'absolute');
        width -= siblings.reduce((total, child) => total + child.getBoundingClientRect().width, 0);
        width -= (parseFloat(layout.columnGap) || 0) * siblings.length;
    }
    const font = getComputedStyle(name);
    width -= parseFloat(font.paddingLeft || 0) + parseFloat(font.paddingRight || 0);
    let height = Infinity;
    if (kind === 'roster' && font.display === 'flex') {
        height = name.clientHeight - parseFloat(font.paddingTop || 0) - parseFloat(font.paddingBottom || 0);
    }
    if (kind === 'selected' && fixedPlayerLayout) {
        const header = name.closest('.player-line');
        const subline = header.querySelector('.player-subline');
        const style = getComputedStyle(header);
        height = header.clientHeight - parseFloat(style.paddingTop || 0) - parseFloat(style.paddingBottom || 0)
            - (subline?.getBoundingClientRect().height ?? 0);
    }
    return [Math.floor(width) - 1, height];
}

function fitPlayerName(name, kind) {
    if (!nicknameMeasure || !name.textContent || !name.getClientRects().length) return;
    const [width, height] = nameSpace(name, kind);
    if (width <= 0 || height <= 0) return;
    const requested = getComputedStyle(document.documentElement).getPropertyValue('--' + kind + '-name-scale');
    const individual = kind === 'team' ? 100 : nicknamePercent(Number(name.dataset.nicknameScale));
    const signature = JSON.stringify([kind, name.textContent, width, height, innerWidth, requested, individual]);
    if (nicknameFits.get(name) === signature) return;
    nicknameFits.set(name, signature);
    if (nameSizeCache.has(signature)) {
        applyNameFit(name, nameSizeCache.get(signature));
        return;
    }
    name.classList.remove('wrap-name');
    name.style.removeProperty('font-size');

    const style = getComputedStyle(name);
    const cssBase = parseFloat(style.fontSize);
    if (!(cssBase > 0)) return;
    const global = parseFloat(requested) || 1;
    // 100% leaves the normal HUD typography unchanged. Keep the final
    // product in the existing readable 50–150% range, even if the global
    // and individual preferences both sit at an extreme.
    const relative = individual === 100 ? 1 :
        Math.max(.5, Math.min(1.5, global * individual / 100)) / global;
    const base = cssBase * relative;
    const line = (parseFloat(style.lineHeight) || cssBase * 1.08) / cssBase;
    const minimum = Math.min(base, kind === 'selected' ? 10 : 8);
    const text = style.textTransform === 'uppercase' ? name.textContent.toLocaleUpperCase() : name.textContent;
    const spacing = parseFloat(style.letterSpacing) || 0;
    // Canvas measurement uses the same weight/font as the painted label.
    function lineCount(size) {
        const linesAllowed = Math.min(2, Math.floor((height + .01) / (size * line)));
        if (linesAllowed < 1) return Infinity;
        nicknameMeasure.font = style.fontStyle + ' ' + style.fontWeight + ' ' + size + 'px ' + style.fontFamily;
        const measure = value => nicknameMeasure.measureText(value).width + spacing * Math.max(0, [...value].length - 1);
        if (measure(text) <= width) return 1;
        if (linesAllowed === 1) return Infinity;
        let count = 1, current = '';
        for (const char of text) {
            if (measure(current + char) > width) {
                if (++count > linesAllowed || measure(char) > width) return Infinity;
                current = '';
            }
            current += char;
        }
        return count;
    }
    if (lineCount(base) === 1) {
        rememberNameFit(name, signature, {size: relative !== 1 ? base : null, wrap: false});
        return;
    }
    let chosen = base;
    let count = lineCount(base);
    if (!Number.isFinite(count)) {
        // Search for the largest readable fitting size, limiting DOM reads
        // and work even when a player has an unusually long Unicode name.
        let low = minimum, high = base;
        count = lineCount(minimum);
        if (!Number.isFinite(count)) {
            chosen = minimum;
            count = height >= minimum * line * 2 ? 2 : 1;
        } else {
            for (let attempt = 0; attempt < 9; attempt++) {
                const middle = (low + high) / 2;
                if (Number.isFinite(lineCount(middle))) low = middle;
                else high = middle;
            }
            chosen = low;
            count = lineCount(chosen);
        }
    }
    // For exceptionally long labels the readable floor and the bounded
    // layout take precedence; the title always carries the entire name.
    rememberNameFit(name, signature, {size: chosen < base || relative !== 1 ? chosen : null, wrap: count === 2});
}

function fitBroadcastNames() {
    for (const name of document.querySelectorAll('.roster .name')) fitPlayerName(name, 'roster');
    for (const name of document.querySelectorAll('.team b')) fitPlayerName(name, 'team');
    const selected = node('player-name');
    if (selected) fitPlayerName(selected, 'selected');
}

function renderTeamLogo(teamName, source) {
    // Team logos are normalized inline PNGs from the tournament database.
    // Reject any other scheme/format so a custom settings payload cannot issue network requests.
    const logo = typeof source === 'string' && source.length <= 1572886 &&
        /^data:image\/png;base64,iVBORw0KGgo[A-Za-z0-9+/]*={0,2}$/.test(source) ? source : '';
    const teamBox = teamName.parentElement;
    const emblem = teamBox.querySelector('.team-emblem');
    let image = teamBox.querySelector('img.team-logo');
    if (!image && !logo) return;
    if (!image) {
        image = element('img', 'team-logo');
        image.alt = '';
        image.setAttribute('aria-hidden', 'true');
        teamName.before(image);
    }
    image.hidden = !logo;
    if (emblem) emblem.hidden = Boolean(logo);
    if (logo) {
        if (image.getAttribute('src') !== logo) image.src = logo;
    } else image.removeAttribute('src');
}

function renderSeries(settings) {
    const series = settings.showSeries === false ? null : seriesScore(settings);
    const banner = node('series');
    let plates = document.querySelector('.matchbar[data-team-plates]');
    // Older official Battle Report layouts share this renderer but predate the
    // opt-in attribute. Accept only the known header structure in the official
    // package and its standard copies, including locally adjusted CSS/markup.
    if (!plates && /^\/hud\/packages\/battle-report(?:-stock(?:-[0-9]{1,8})?)?\//.test(location.pathname)) {
        const legacy = document.querySelector('.scoreboard > .matchbar');
        if (legacy?.querySelector(':scope > .team.left > b#left-name') &&
            legacy.querySelector(':scope > .team.right > b#right-name') &&
            legacy.querySelector(':scope > .match-seal > #series') === banner) {
            legacy.setAttribute('data-team-plates', '');
            legacy.setAttribute('data-legacy-team-plates', '');
            plates = legacy;
        }
    }
    // Unrelated custom templates keep their own textual scoreboard.
    banner.hidden = Boolean(plates) || !series;
    if (!plates) {
        if (series) {
            banner.textContent = 'BO' + series.bestOf + (series.wins ? ' · ' + series.wins.join('–') : '');
            banner.title = 'Формат серии: BO' + series.bestOf;
        }
        return;
    }
    document.documentElement.toggleAttribute('data-hide-matchbar', settings.showMatchBar === false);
    document.documentElement.toggleAttribute('data-hide-teamnames', settings.showTeamNames === false);
    for (const [index, side] of ['left', 'right'].entries()) {
        const team = node(side + '-name').parentElement;
        let bar = team.querySelector('.team-series');
        if (!bar) {
            bar = element('div', 'team-series');
            bar.setAttribute('role', 'img');
            team.append(bar);
        }
        bar.hidden = !series;
        team.toggleAttribute('data-series', Boolean(series));
        if (!series) continue;
        const wins = series.wins?.[index];
        const signature = series.bestOf + ':' + (wins ?? '?');
        if (bar.dataset.score === signature) continue;
        bar.dataset.score = signature;
        const label = 'BO' + series.bestOf + ' · ' + (wins == null ? 'Счёт неизвестен' : 'Победы: ' + wins);
        bar.title = label;
        bar.setAttribute('aria-label', label);
        bar.toggleAttribute('data-unknown', wins == null);
        const target = Math.floor(series.bestOf / 2) + 1;
        bar.style.setProperty('--series-count', String(target));
        bar.replaceChildren(...Array.from({ length: target }, (_, index) => {
            const segment = element('span', 'series-segment');
            segment.setAttribute('aria-hidden', 'true');
            segment.toggleAttribute('data-won', wins != null && index < wins);
            return segment;
        }));
    }
}

function renderTeam(side, team, name, color, selected, catalog, logo) {
    document.documentElement.style.setProperty('--' + side, color);
    const teamName = node(side + '-name');
    teamName.textContent = name;
    teamName.title = name;
    renderTeamLogo(teamName, logo);
    const charges = node(side + '-rejuvenator');
    charges.hidden = !Number.isInteger(team?.rejuvenatorCharges) || team.rejuvenatorCharges <= 0;
    if (!charges.hidden) {
        charges.textContent = String(team.rejuvenatorCharges);
        charges.title = 'Заряды Rejuvenator: ' + charges.textContent;
        charges.setAttribute('aria-label', charges.title);
    }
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
    const players = team?.players ?? [];
    const target = selected && fixedPlayerLayout ? players.find(player => player.name === selected.player) : null;
    const targetState = target ? heroPortraitState(target, selected) : null;
    const observedHealth = target ? healthPercent(selected) : undefined;
    const signature = JSON.stringify([selected?.player, targetState, observedHealth, players, catalog?.fingerprint]);
    if (tables.get(side) !== signature) {
        roster.replaceChildren(...players.map(player => playerRow(player, selected, catalog, observedHealth)));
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

function itemCaption(item, catalog) {
    const name = fixedPlayerLayout ? englishItemName(item, battleAssets, catalog) : item.name;
    if (name && name !== 'Unknown item') return name;
    if (item.name && !/^unknown(?: item)?$/i.test(item.name)) return item.name;
    const label = catalog?.itemNames?.[item.id ?? item.itemId];
    return label || (item.id ?? item.itemId ? '#' + (item.id ?? item.itemId) : 'Item');
}

function renderSlots(list, slots, kind, elapsed, player, catalog, bindings = []) {
    list.parentElement.hidden = !slots?.length;
    if (!slots?.length) {
        list.replaceChildren();
        return;
    }
    const old = Array.from(list.children);
    const showUpgradePips = fixedPlayerLayout && kind === 'ability';
    const showBinding = !fixedPlayerLayout || kind === 'item' && list.id === 'active-item-slots';
    const rows = slots.map((slot, index) => {
        if (!slot) {
            if (old[index]?.classList.contains('empty-slot')) return old[index];
            const empty = element('li', 'empty-slot');
            empty.setAttribute('aria-label', 'Пустой слот ' + (bindings[index] ?? index + 1));
            if (bindings[index]) empty.append(element('span', 'binding', bindings[index]));
            return empty;
        }
        const bindingIndex = /^[1-4]$/.test(slot.key || '') ? Number(slot.key) - 1 : null;
        const slotIndex = slot.index ?? (slots.length === 4 ? index : bindingIndex);
        const id = (kind === 'item' ? itemId(slot, catalog, battleAssets?.itemAliases) : slot.id) ?? (kind === 'ability' && slotIndex != null
            ? catalog?.heroSlots?.[nativeHero(player, catalog)]?.[slotIndex + 1] : undefined)
            ?? catalog?.abilityNames?.[localizedKey(slot.name)];
        const tile = catalog?.abilityIcons?.[id];
        const caption = kind === 'item' ? itemCaption({ ...slot, id }, catalog) : slot.name;
        const image = tile ? undefined : iconKey(slot, kind, player?.hero, slotIndex) ?? iconKey({ ...slot, name: caption }, kind, player?.hero, slotIndex);
        const tier = kind === 'item' ? catalog?.itemTiers?.[id] : undefined;
        const identity = JSON.stringify([id, image, caption, slot.key, tier, artRevision]);
        let cell = old[index];
        if (!cell || cell.dataset.identity !== identity) {
            cell = document.createElement('li');
            cell.dataset.identity = identity;
            cell.title = caption || '';
            const artwork = icon(image, caption || slot.key, tile, catalog);
            cell.append(artwork);
            if (showBinding && slot.key) cell.append(element('span', 'binding', slot.key));
            if (kind === 'item' && Number.isInteger(tier) && tier >= 1 && tier <= 5) {
                const badge = element('span', 'item-tier', 'T' + tier);
                badge.dataset.tier = String(tier);
                badge.setAttribute('aria-label', 'Тир ' + tier);
                cell.append(badge);
            }
            if (kind === 'ability') {
                const level = element('span', showUpgradePips ? 'slot-level upgrade-pips' : 'slot-level');
                if (showUpgradePips) {
                    level.setAttribute('role', 'img');
                    level.append(...Array.from({ length: 3 }, () => element('span', 'upgrade-pip')));
                }
                cell.append(level);
                cell.append(element('span', 'slot-count ability-stacks'), element('span', 'slot-count ability-charges'));
            }
            cell.append(element('span', 'cooldown'));
        }
        if (kind === 'ability') {
            const rank = player?.abilitySlots?.find(s => s?.index === slotIndex);
            const learned = (slotIndex === 3 ? player?.ultimate?.unlocked : undefined) ??
                slot.unlocked ?? rank?.unlocked;
            cell.toggleAttribute('data-untrained', learned === false);
            const level = cell.querySelector('.slot-level');
            level.hidden = !Number.isInteger(slot.level) || slot.level < 0;
            if (!level.hidden) {
                if (showUpgradePips) {
                    Array.from(level.children).forEach((pip, index) => pip.toggleAttribute('data-lit', index < slot.level));
                } else level.textContent = String(slot.level);
                level.setAttribute('aria-label', 'Уровень ' + slot.level);
            }
            for (const [field, prefix, label] of [['stacks', '×', 'Стаки'], ['charges', '', 'Заряды']]) {
                const counter = cell.querySelector('.ability-' + field);
                const count = slot[field];
                counter.hidden = !Number.isInteger(count) || count < 0;
                if (!counter.hidden) {
                    const text = prefix + count;
                    if (counter.textContent !== text) counter.textContent = text;
                    counter.title = label + ': ' + count;
                }
            }
        }
        const cooldown = Number.isFinite(slot.cooldown) ? Math.max(0, slot.cooldown - elapsed) : null;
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
        const visible = reported?.find(slot => slot && (slot.index === index ||
            (/^[1-4]$/.test(slot.key || '') && Number(slot.key) - 1 === index)))
            ?? (reported?.length === 4 ? reported[index] : null);
        if (visible && visible.id != null && String(visible.id) !== String(id)) return [{...visible, index}];
        return [{ ...visible, index, id }];
    });
}

function renderLoadout(selected, preview, player, catalog) {
    const elapsed = preview ? ((performance.now() - previewStart) / 1000) % 32 : 0;
    let abilities = selected.abilitySlots;
    if (!preview && catalog && Array.isArray(selected.loadout)) {
        const signatures = bySlot(abilities, selected.loadout, 0);
        if (signatures.length && !(abilities?.length > 0)) abilities = signatures;
        else if (signatures.length) {
            // Native slots own live stacks, charges, cooldowns and upgrade level.
            // Relay identities may fill an absent ID, but must not replace a
            // partially reported native loadout.
            abilities = abilities.map((slot, index, rows) => {
                if (!slot) return slot;
                const key = /^[1-4]$/.test(slot.key || '') ? Number(slot.key) - 1 : null;
                const position = slot.index ?? key ?? (rows.length === 4 ? index : null);
                const relay = signatures.find(entry => entry.index === position);
                return relay && slot.id == null ? {...slot, id: relay.id, index: position} : slot;
            });
        }
    }
    renderSlots(node('ability-slots'), abilities, 'ability', elapsed, player, catalog);
    const options = {context: displayedSelection, seconds: purchaseClock,
        aliases: battleAssets?.itemAliases, itemNames: battleAssets?.itemNames,
        ownedIds: selected.ownedItemIds ?? player?.ownedItemIds ?? player?.ownedItems,
        sourceSeconds: selected.inventoryGameSeconds ?? player?.inventoryGameSeconds};
    const activeItems = (selected.itemSlots ?? []).map((item, index, rows) =>
        item && rows.length === 4 && item.index == null && !item.key ? {...item,index} : item);
    const nativeItems = [...activeItems, ...(selected.passiveItemSlots ?? []).filter(item => !item.empty && !item.key)
        .map(item => ({...item,index:-1}))];
    // Older managers serve their own inventory.js. Supply only unbound
    // identities for the bag, never historical cooldowns or key bindings.
    if (!preview && options.ownedIds == null) {
        const last = player?.lastSeenInventory ?? selected.lastSeenInventory;
        const age = purchaseClock - last?.gameSeconds;
        const ids = new Set(player?.visibleItemIds ?? selected.visibleItemIds ?? []);
        if (Number.isFinite(purchaseClock) && age >= 0 && age <= 60)
            for (const id of last?.ids ?? []) ids.add(id);
        for (const id of ids) nativeItems.push({id,index:-1});
    }
    const items = preview ? inventory(nativeItems, null, catalog, options) :
        trackInventory(nativeItems, selected.loadout ?? player?.loadout, catalog, options);
    const { active, passive } = splitInventory(items);
    const activeSlots = fixedPlayerLayout || active.some(Boolean) ? active : [];
    renderSlots(node('active-item-slots'), activeSlots,
        'item', elapsed, undefined, catalog, ACTIVE_KEYS);
    let bag = passive;
    if (fixedPlayerLayout) {
        const key = JSON.stringify([selected.player, player?.heroId ?? player?.hero, preview]);
        const seen = bagSlotsSeen.get(key) ?? new Set();
        if (selected.player) bagSlotsSeen.set(key, seen);
        bag = purchaseOrder(items, selected.purchaseHistory ?? player?.purchaseHistory, battleAssets?.itemAliases, seen);
    }
    renderSlots(node('item-slots'), bag, 'item', elapsed, undefined, catalog);
    return bag;
}

// Inventory proves ownership, not the time of a purchase. Keep these untimed
// rows local to the list so a camera switch never generates a purchase alert.
function withOwnedItems(history, bag, catalog) {
    if (history.length >= 4) return history;
    const known = new Set();
    function remember(item, id) {
        const name = localizedKey(itemCaption(item, catalog));
        const duplicate = (id != null && known.has(String(id))) || (name && known.has(name));
        if (id != null) known.add(String(id));
        if (name) known.add(name);
        return duplicate;
    }
    const result = [...history];
    for (const event of history) remember(event, event.itemId);
    for (const slot of [...bag].reverse()) {
        if (!slot || slot.empty) continue;
        const id = itemId(slot, catalog, battleAssets?.itemAliases);
        if (remember(slot, id)) continue;
        result.push({itemId:id, name:itemCaption(slot, catalog), image:slot.image, icon:slot.icon});
        if (result.length === 4) break;
    }
    return result;
}

function clearHealthLoss(reset = false, fade = false) {
    clearTimeout(healthLossTimer);
    healthLossTimer = undefined;
    const track = node('health-bar');
    track?.removeAttribute('data-recent-loss');
    if (!fade && track) {
        // On heal, camera swap, or discontinuity, discard the old interval
        // immediately instead of fading a different player's stale damage.
        track.style.removeProperty('--health-loss-from');
        track.style.removeProperty('--health-loss-to');
    }
    if (reset) healthSample = undefined;
}

// A damage chip represents the exact interval between consecutive verified
// readings of the same living camera target, not an inferred hit or a timer
// refreshed by repeated copies of the same telemetry packet.
function paintHealthLoss(selected, health, exact, identity, sampledAt, changed) {
    if (!fixedPlayerLayout) return !changed;
    const max = exact ? selected.maxHp : 100;
    const raw = exact ? selected.hp : selected.hpPercent;
    const verified = health && Number.isFinite(raw) && raw > 0 && raw <= max &&
        !(Number(selected.respawn) > 0);
    if (!verified) {
        clearHealthLoss(true);
        return false;
    }
    const stamped = Number.isFinite(sampledAt);
    const at = stamped ? sampledAt : performance.now();
    const previous = healthSample;
    const coherent = !changed && previous?.identity === identity &&
        previous.max === max && previous.exact === Boolean(exact) &&
        previous.stamped === stamped && at >= previous.at && at - previous.at <= 1500;
    healthSample = {identity, max, exact: Boolean(exact), stamped, at, value:health.value, percent:health.percent};
    if (!coherent || health.value > previous.value) {
        clearHealthLoss();
        return coherent;
    }
    if (health.value < previous.value) {
        const track = node('health-bar');
        track.style.setProperty('--health-loss-from', health.percent + '%');
        track.style.setProperty('--health-loss-to', previous.percent + '%');
        track.setAttribute('data-recent-loss', '');
        clearTimeout(healthLossTimer);
        healthLossTimer = setTimeout(() => clearHealthLoss(false, true), 700);
    }
    return true;
}

function renderHealth(selected, changed, identity, sampledAt) {
    const exact = meter(selected.hp, selected.maxHp);
    const health = exact ?? meter(selected.hpPercent, 100);
    node('health').hidden = !health;
    const continuous = paintHealthLoss(selected, health, exact, identity, sampledAt, changed);
    if (!health) return;
    const max = exact ? selected.maxHp : 100;
    node('health-value').textContent = exact ? quantity.format(health.value) + ' / ' + quantity.format(max) + ' HP' :
        quantity.format(health.value) + ' % HP';
    node('regen').textContent = selected.regen ?? '';
    node('health-bar').setAttribute('aria-valuemax', String(max));
    node('health-bar').setAttribute('aria-valuenow', String(health.value));
    const width = health.percent + '%';
    const bar = node('health-fill');
    if (!continuous) {
        // Rebaselining a new target or a discontinuous sample must not look
        // like damage or healing from the previous player.
        bar.style.transition = 'none';
        bar.style.width = width;
        bar.getBoundingClientRect();
        bar.style.removeProperty('transition');
    } else if (bar.style.width !== width) {
        bar.style.width = width;
    }
}

function formatQuantity(value, maximum) {
    if (!Number.isFinite(value) || value < 0) return '';
    return quantity.format(value) + (Number.isFinite(maximum) && maximum > 0 ? ' / ' + quantity.format(maximum) : '');
}

function paintVitals(selected, identity, sampledAt) {
    const values = [
        ['stamina', formatQuantity(selected.stamina, selected.maxStamina)],
        ['insecure', formatQuantity(insecureReading(selected.insecureSouls, identity, purchaseClock))],
    ];
    if (node('ammo')) {
        const reading = ammoReading(selected, identity, sampledAt ?? performance.now());
        values.push(['ammo', reading?.infinite ? '∞' : formatQuantity(reading?.ammo, reading?.maxAmmo)]);
    }
    for (const [field, value] of values) {
        node(field).hidden = !value;
        node(field + '-value').textContent = value;
    }
    const vitals = node('vitals');
    if (vitals) vitals.hidden = !values.some(([, value]) => value);
}

function hidePurchase() {
    clearTimeout(purchaseTimer);
    node('purchase').hidden = true;
}

function purchaseIcon(item, caption, catalog) {
    return icon(iconKey({ ...item, name: caption }, 'item'), caption, catalog?.abilityIcons[item.itemId], catalog);
}

function renderPurchase(item, enabled, catalog, hero) {
    if (!enabled) { hidePurchase(); return; }
    if (!item) return;
    hidePurchase();
    const caption = itemCaption(item, catalog);
    node('purchase-art').replaceChildren(purchaseIcon(item, caption, catalog));
    node('purchase-name').textContent = caption;
    const buyer = node('purchase-buyer');
    if (buyer) {
        buyer.hidden = !hero;
        buyer.textContent = hero ?? '';
    }
    node('purchase').hidden = false;
    purchaseTimer = setTimeout(hidePurchase, item.noticeMs ?? 4000);
}

function renderPurchaseHistory(items, catalog, visible = Boolean(items.length), hero, duration) {
    const region = node('purchase-history');
    if (!visible) {
        fadeVisibility(region, false, duration);
        return;
    }
    const headingHero = node('purchase-hero');
    if (headingHero) {
        headingHero.hidden = !hero;
        if (headingHero.textContent !== (hero ?? '')) headingHero.textContent = hero ?? '';
    }
    const signature = JSON.stringify([items, catalog?.fingerprint, Boolean(atlas)]);
    if (historySignature === signature) {
        fadeVisibility(region, true, duration);
        return;
    }
    historySignature = signature;
    const list = node('purchase-history-list');
    list.replaceChildren(...items.map(item => {
        const seconds = Math.floor(item.gameSeconds);
        const time = !Number.isFinite(seconds) ? '—' : Math.floor(seconds / 60) + ':' + String(seconds % 60).padStart(2, '0');
        const row = element('li', '');
        const caption = itemCaption(item, catalog);
        row.title = time + ' · ' + caption;
        row.append(purchaseIcon(item, caption, catalog), element('time', '', time), element('span', 'purchase-item-name', caption));
        return row;
    }));
    fadeVisibility(region, true, duration);
}

function eventBadge(participant, catalog, role = null) {
    const badge = element('span', 'event-player', '');
    badge.dataset.side = participant.side ?? '';
    if (role) badge.dataset.role = role;
    if (participant.player?.hero || participant.player?.heroId != null) badge.append(portrait(participant.player, catalog));
    badge.append(element('span', 'event-player-name', participant.name));
    badge.title = [participant.name, participant.player?.hero].filter(Boolean).join(' · ');
    return badge;
}


function killParticipant(teams, name, side, heroId) {
    const who = eventParticipant(teams, name, side);
    if (!who) return null;
    if (Number.isSafeInteger(heroId) && heroId > 0)
        who.player = {...who.player, heroId};
    return who;
}

function killAssists(event, teams, killer) {
    if (!killer || !Array.isArray(event.assists)) return [];
    return event.assists.slice(0, 5)
        .filter(who => who && who.side === killer.side && who.name !== event.actor && who.name !== event.target)
        .map(who => killParticipant(teams, who.name, who.side, who.heroId)).filter(Boolean);
}

function killParticipants(event, killer, victim, assists, catalog) {
    const names = element('span', 'event-participants kill-duel');
    names.dataset.layout = killer && victim ? 'pair' : killer ? 'killer' : 'victim';
    if (killer) names.append(eventBadge(killer, catalog, 'killer'));
    if (killer && victim) {
        const join = element('span', 'event-arrow', '→');
        join.setAttribute('aria-hidden', 'true');
        names.append(join);
    }
    if (!killer && victim) names.append(element('span', 'kill-world', 'Выбытие'));
    if (victim) names.append(eventBadge(victim, catalog, 'victim'));
    if (killer) {
        const extras = element('span', 'kill-extras');
        extras.dataset.side = killer.side ?? '';
        for (const helper of assists) {
            if (!helper.player?.hero && helper.player?.heroId == null) continue;
            const art = portrait(helper.player, catalog);
            // Keep actual portraits; do not manufacture hero initials as art.
            if (!art.classList.contains('has-art')) continue;
            art.classList.add('kill-assist');
            art.title = 'Помощь' + ' · ' + helper.name;
            art.setAttribute('aria-label', art.title);
            extras.append(art);
        }
        if (Number.isSafeInteger(event.souls) && event.souls > 0 && event.souls <= 1000000)
            extras.append(element('span', 'kill-reward', '+' + quantity.format(event.souls) + ' душ'));
        if (extras.children.length) names.append(extras);
    }
    return names;
}

const objectiveLabels = {
    urnPickup: 'Урна подобрана', urnDelivery: 'Урна доставлена',
    midBossKilled: 'Мид-босса убили', rejuvenatorClaimed: 'Rejuvenator забрали',
};

function renderEventFeed(telemetry, enabled, teams, catalog, settings = {}) {
    const claims = observeClaims(telemetry);
    const activeClaims = enabled && settings.showRejuvenators !== false && settings.showRejuvenatorClaims !== false ? claims : [];
    const feed = node('event-feed');
    const groupedClaims = (telemetry?.midBoss?.claims ?? []).length > 0;
    const events = enabled && Array.isArray(telemetry?.events) ? telemetry.events.filter(event =>
        event?.kind !== 'rejuvenatorClaimed' || !groupedClaims) : [];
    const lastClaim = activeClaims.filter(claim => Number.isFinite(claim.at) && claim.at > 0).at(-1);
    const claimEvent = lastClaim ? {id:'rejuvenator-group:' + lastClaim.id, kind:'rejuvenatorClaimed',
        at:lastClaim.at, gameClock:lastClaim.gameClock, gameSeconds:lastClaim.gameSeconds} : null;
    const ordered = orderFeed(telemetry, claimEvent ? [...events,claimEvent] : events);
    const cards = ordered.filter(event => event.id !== claimEvent?.id).slice(0,4);
    const claimIndex = claimEvent ? ordered.findIndex(event => event.id === claimEvent.id) : -1;
    const claimNames = activeClaims.map(claim => selectedRosterMember({player: claim.player, side: claim.side}, teams)?.player?.displayName || claim.player || '—');
    const withPortraits = feed.hasAttribute('data-portraits');
    const mapped = cards.map(event => {
        const pair = withPortraits ? [
            killParticipant(teams, event.actor, event.actorSide, event.actorHeroId),
            killParticipant(teams, event.target, event.targetSide, event.targetHeroId),
        ] : [];
        const participants = pair.filter(Boolean);
        const helpers = event.kind === 'kill' ? killAssists(event, teams, pair[0]) : [];
        return [event, participants, pair, helpers];
    });
    feed.hidden = !cards.length && !activeClaims.length;
    const signature = JSON.stringify([cards, activeClaims, claimNames, claimIndex,
        mapped.map(([, who, , helpers]) => [...who, ...helpers].map(({name, side, player}) =>
        [name, side, player?.heroId, player?.hero])), withPortraits && Boolean(atlas),
        withPortraits && catalog?.fingerprint, withPortraits && catalog?.image, withPortraits && catalog?.artReady]);
    if (eventSignature === signature) return;
    eventSignature = signature;
    const rows = mapped.map(([event, participants, pair, helpers]) => {
        const row = element('li', '');
        row.dataset.kind = event.kind;
        row.dataset.eventId = event.id;
        const objective = objectiveLabels[event.kind];
        const label = objective ?? (event.actor ? 'Убийство' : 'Выбытие');
        const names = [event.actor ?? event.teamName, event.target].filter(name => typeof name === 'string' && name.trim()).join(' → ');
        const awards = [Number.isFinite(event.souls) && '+' + quantity.format(event.souls) + ' душ',
                        Number.isFinite(event.durationSeconds) && event.durationSeconds + ' с в пути'].filter(Boolean);
        const details = [event.gameClock, ...awards].filter(Boolean);
        const compact = withPortraits && (objective || participants.length);
        if (compact) {
            row.dataset.compact = '';
            row.title = [label, names, ...details].filter(Boolean).join(' · ');
            row.setAttribute('aria-label', row.title);
        } else row.append(element('strong', '', label));
        if (withPortraits && event.kind === 'kill' && participants.length) {
            row.classList.add('kill-event');
            row.append(killParticipants(event, pair[0], pair[1], helpers, catalog));
        } else if (participants.length || compact && objective) {
            const names = element('span', 'event-participants');
            if (participants.length) names.append(eventBadge(participants[0], catalog));
            else if (event.teamName) {
                const team = element('span', 'event-player');
                team.dataset.side = event.actorSide ?? '';
                team.append(element('span', 'event-player-name', event.teamName));
                names.append(team);
            }
            if (participants.length === 2) {
                const arrow = element('span', 'event-arrow', '→');
                arrow.setAttribute('aria-hidden', 'true');
                names.append(arrow, eventBadge(participants[1], catalog));
            }
            if (compact && objective) {
                const tag = element('span', 'event-objective');
                tag.dataset.side = event.actorSide ?? participants[0]?.side ?? '';
                if (event.kind === 'urnPickup' || event.kind === 'urnDelivery') {
                    const glyph = urnIcon(catalog);
                    if (glyph) tag.append(glyph);
                }
                tag.append(element('span', 'event-label', event.kind==='urnDelivery' && !event.actor && !event.teamName ? label+' · '+'Игрок неизвестен' : label));
                if (awards.length) tag.append(element('span', 'event-awards', awards.join(' · ')));
                names.append(tag);
            }
            row.append(names);
        } else if (names) row.append(element('span', 'event-names', names));
        if (!compact && details.length) row.append(element('small', '', details.join(' · ')));
        return row;
    });
    if (activeClaims.length) {
        const row = element('li', 'hud-claims');
        row.dataset.kind = 'rejuvenatorClaimed';
        row.dataset.eventId = claimEvent?.id ?? '';
        row.dataset.compact = '';
        row.setAttribute('role', 'group');
        row.setAttribute('aria-label', 'Rejuvenator');
        const title = element('strong', 'rejuvenator-feed-title', 'Rejuvenator');
        row.append(title);
        const list = element('span', 'hud-claim-list');
        for (const [index, claim] of activeClaims.entries()) {
            const chip = element('span', 'hud-claim hud-side-' + claim.side);
            chip.dataset.side = String(claim.side);
            chip.append(element('i', '', String(index + 1)), element('b', '', claimNames[index]));
            list.append(chip);
        }
        row.append(list);
        rows.splice(claimIndex < 0 ? rows.length : Math.min(claimIndex,rows.length), 0, row);
    }
    feed.replaceChildren(...rows);
}

function renderRiftWarning(rift, settings) {
    const warning = node('rift-warning');
    const current = riftWarningState(rift, settings);
    warning.hidden = !current;
    if (!current) return;
    const seconds = current.seconds !== undefined ? ' ' + (current.estimated ? '≈ ' : '') + current.seconds + ' с' : '';
    const message = (current.seconds !== undefined ? 'Рифт появится через' : 'Ожидается рифт') + seconds +
        (current.location ? ' · ' + current.location : '');
    if (warning.textContent !== message) warning.textContent = message;
}

function observedHero(selected, teams) {
    return selectedRosterMember(selected, teams)?.player ?? selected;
}

function renderPlayer(selected, teams, preview, catalog, selection, sampledAt, settings, purchaseNotice) {
    const player = observedHero(selected, teams);
    const identity = JSON.stringify(Number.isSafeInteger(selection)
        ? [purchaseMatch, selection, localizedKey(selected.player), preview]
        : [purchaseMatch, selected.side ?? player.side, selected.heroId ?? player.heroId, selected.player, preview]);
    const changed = displayedSelection !== identity;
    if (changed) hidePurchase();
    displayedSelection = identity;
    const name = node('player-name');
    name.textContent = selected.displayName || player.displayName || selected.player;
    name.dataset.nicknameScale = String(nicknamePercent(selected.nicknameScale ?? player.nicknameScale));
    name.title = name.textContent;
    node('hero-name').textContent = player.hero ?? '';
    node('player-stealth').hidden = selected.invisible !== true && player.invisible !== true;
    const frame = node('player-portrait');
    frame.hidden = !player.hero && player.heroId == null;
    const state = fixedPlayerLayout ? heroPortraitState(player, selected) : 'normal';
    const appearance = JSON.stringify([player.hero, player.heroId, catalog?.fingerprint, Boolean(atlas), state]);
    frame.toggleAttribute('data-critical-portrait', state === 'critical');
    if (!frame.hidden) {
        if (frame.dataset.appearance !== appearance) {
            frame.replaceChildren(portrait(player, catalog, state));
            frame.dataset.appearance = appearance;
        }
        paintUrnCarrier(frame, !node('health-effects') && player.carryingUrn, catalog);
        paintRejuvenator(fixedPlayerLayout ? frame : frame.firstElementChild, selected.rejuvenator ?? player.rejuvenator);
    }
    renderHealth({...selected, respawn:selected.respawn ?? player.respawn}, changed, identity, sampledAt);
    paintVitals(selected, identity, sampledAt);
    const bag = renderLoadout(selected, preview, player, catalog);
    renderPurchase(purchaseNotice, settings.showItemPurchases !== false, catalog, player.hero);
    const history = fixedPlayerLayout
        ? withOwnedItems(recentPlayerPurchases(selected, player), bag, catalog)
        : recentPurchases(selected.purchaseHistory);
    const showHistory = settings.showPurchaseHistory === true;
    renderPurchaseHistory(history, catalog, showHistory && history.length > 0, player.hero, settings.observerFadeMs);
}

function render({ telemetry, settings = {}, preview }) {
    renderNameScales(settings);
    const parts = /^(\d{1,4}):([0-5]\d)$/.exec(telemetry?.gameClock ?? '');
    const seconds = parts ? Number(parts[1])*60 + Number(parts[2]) : null;
    if (telemetry?.matchId !== purchaseMatch || (seconds !== null && Number.isFinite(purchaseClock) && seconds < purchaseClock)) {
        hidePurchase();
        clearHealthLoss(true);
    }
    purchaseMatch = telemetry?.matchId;
    purchaseClock = seconds;
    const purchaseNotice = observePurchase(telemetry);
    node('hud').hidden = !telemetry;
    if (!telemetry) {
        displayedSelection = undefined;
        clearHealthLoss(true);
        insecureReading();
        observeClaims();
        orderFeed();
        bagSlotsSeen.clear();
        trackInventory([], null, undefined, {});
        ammoReading();
        hidePurchase();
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
        renderEventFeed(telemetry, settings.showEventFeed !== false, teams, catalog, settings);
        renderRiftWarning(telemetry.rift, settings);
        renderSeries(settings);
        renderTeam('left', left, settings.leftName ?? '', settings.leftColor ?? '#f5b868', selected, catalog, settings.leftLogo);
        renderTeam('right', right, settings.rightName ?? '', settings.rightColor ?? '#81c6ed', selected, catalog, settings.rightLogo);
    }
    const showPlayer = variant !== 'scoreboard' && settings.showPlayer !== false;
    node('player').hidden = !showPlayer || !selected?.player;
    if (showPlayer && selected?.player) renderPlayer(selected, teams, preview, catalog, telemetry.selection, telemetry.sampledAt, settings, purchaseNotice);
    else {
        displayedSelection = undefined;
        clearHealthLoss(true);
        insecureReading();
        trackInventory([], null, undefined, {});
        ammoReading();
        renderPurchase(null, false, catalog);
    }
}

async function loadGameArt(paint) {
    if (artLoading) return;
    artLoading = true;
    try {
        const response = await fetch('/game-icons/catalog.json', {cache: 'no-cache'});
        if (!response.ok) return;
        const catalog = await response.json();
        if (!/^icons-[0-9a-f]{16}\.webp$/.test(catalog.image)) return;
        const cacheVersion = JSON.stringify(catalog);
        if (gameAtlas?.cacheVersion === cacheVersion && gameAtlas.artReady) return;
        // Do not advertise atlas cells until the new image can actually be decoded.
        const image = new Image();
        image.src = '/game-icons/' + catalog.image;
        const artReady = await image.decode().then(() => true, () => false);
        if (!artReady && gameAtlas?.cacheVersion === cacheVersion) return;
        // Names, IDs and tiers are useful even if the texture is temporarily
        // unavailable; do not use stale coordinates from a different sheet.
        gameAtlas = { ...catalog, ...(!artReady && {abilityIcons: {}, heroIcons: {}}),
            artReady, cacheVersion, itemIds: new Set(catalog.items) };
        artRevision += 1;
        if (latest && !latest.preview) {
            for (const id of ['ability-slots', 'active-item-slots', 'item-slots']) node(id).replaceChildren();
        }
        tables.clear();
        if (latest && !latest.preview) paint(latest);
    } catch {} finally { artLoading = false; }
}
export function startBroadcast({ transform = state => state, afterRender = () => {}, fixedLayout = false } = {}) {
    fixedPlayerLayout = fixedLayout;
    const paint = state => {
        renderPlayerEffects(state);
        render(state);
        afterRender(state, gameAtlas);
        renderMatchExtras(state, gameAtlas, battleAssets);
        fitBroadcastNames();
    };
    window.addEventListener('resize', fitBroadcastNames);
    if (document.fonts) document.fonts.ready.then(() => {
        nicknameFits = new WeakMap();
        nameSizeCache.clear();
        fitBroadcastNames();
    });
    // The compact item-value widget changes the space beside the selected
    // player after its dynamic stylesheet arrives.
    const headerIdentity = document.querySelector('.player-identity');
    if (headerIdentity && typeof ResizeObserver === 'function') {
        new ResizeObserver(fitBroadcastNames).observe(headerIdentity);
    }
    const refreshGameArt = () => loadGameArt(paint);
    refreshGameArt();
    setInterval(refreshGameArt, 1500);

    fetch('icons.json').then(response => response.ok ? response.json() : null).then(icons => {
        if (!icons) return;
        atlas = icons;
        tables.clear();
        for (const id of ['ability-slots', 'active-item-slots', 'item-slots']) node(id).replaceChildren();
        if (latest) paint(latest);
    }).catch(() => {});

    const subscribe = () => window.DeadlockHUD.subscribe(state => {
        latest = transform(state);
        paint(latest);
    });
    if (fixedPlayerLayout) {
        fetch('battle-assets.json').then(response => response.ok ? response.json() : null)
            .then(assets => { battleAssets = assets; })
            .catch(() => {}).finally(subscribe);
    } else subscribe();
    setInterval(() => {
        if (latest?.preview && latest.telemetry?.selected && !node('player').hidden) {
            const { selected, teams } = latest.telemetry;
            renderLoadout(selected, true, observedHero(selected, teams ?? []));
        }
    }, 150);
    setInterval(() => {
        if (variant !== 'player' && latest?.telemetry) {
            renderEventFeed(latest.telemetry, latest.settings?.showEventFeed !== false,
                latest.telemetry.teams ?? [], latest.preview ? undefined : gameAtlas, latest.settings);
        }
    }, 1000);
}

if (!document.documentElement.hasAttribute('data-custom-entry')) startBroadcast();
