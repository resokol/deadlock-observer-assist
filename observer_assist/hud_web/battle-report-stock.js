import { startBroadcast } from './overlay.js';
import { visibleBossCountdown } from '/hud-match-clock.js';
import { activeKillStreak, selectedRosterMember, createObservedReading } from '/hud/packages/deadlock-default/signals.js';

const node = id => document.getElementById(id);
const variant = new URLSearchParams(location.search).get('variant');
const number = new Intl.NumberFormat('ru-RU', { maximumFractionDigits: 1 });
const valueText = value => String(value ?? '').replace(/<\/?(?:font|span|b|i)(?:\s[^>]*)?>/gi, '').trim();
const sides = [[2, 'left', 'Янтарные'], [3, 'right', 'Сапфировые']];
const stealthLabels = { spotted: 'Обнаружен', hidden: 'Скрыт', fully: 'Полная невидимость', invisible: 'Невидимость' };
const spentBadges = new Map();
const validSouls = value => Number.isFinite(value) && value >= 0 ||
    typeof value === 'string' && /^(?:\d{1,9}|\d{1,6}(?:[.,]\d{1,3})?[kKmMкКмМ]|\d{1,3}(?:,\d{3})+)$/.test(valueText(value).replace(/\s/g, ''));
const totalSoulsReading = createObservedReading(validSouls);

function observedTotalSouls(telemetry, member) {
    const selected = telemetry?.selected;
    const identity = selected?.player ? JSON.stringify([
        telemetry.matchId, telemetry.selection, selected.player.normalize('NFC'),
        selected.side ?? selected.team, selected._accountId ?? selected.accountId,
    ]) : null;
    const clock = /^(\d{1,4}):([0-5]\d)$/.exec(telemetry?.gameClock ?? '');
    const seconds = clock ? 60 * Number(clock[1]) + Number(clock[2]) : null;
    const player = member?.player;
    const value = validSouls(player?.souls) ? player.souls : player?.netWorth;
    return totalSoulsReading(value, identity, seconds);
}


const blockSettings = [
    'MatchBar', 'TeamNames', 'Clock', 'TeamSouls', 'TeamKills', 'TeamRejuvenators',
    'RosterNames', 'RosterHealth', 'RosterKda', 'RosterSouls', 'RosterUltimates', 'Rejuvenators',
    'PlayerCard', 'PlayerPortrait', 'PlayerName', 'PlayerHero', 'PlayerLevel', 'Health', 'Regen',
    'Stamina', 'PlayerSouls', 'Items', 'Abilities', 'ActiveItems', 'Protection', 'RiftNotice', 'BossNotices',
];

function updateBlockSettings(settings = {}) {
    const root = document.documentElement;
    for (const name of blockSettings) root.toggleAttribute('data-hide-' + name.toLowerCase(), settings['show' + name] === false);
    const percent = Number.isFinite(settings.rosterNameScale) ? Math.max(50, Math.min(150, settings.rosterNameScale)) : 100;
    root.style.setProperty('--roster-name-scale', String(percent / 100));
}

function bossCountdown(telemetry) {
    if (telemetry.matchEnded === true) return null;
    if (!Object.hasOwn(telemetry, 'midBossRespawnAt')) return visibleBossCountdown(telemetry.midBossTimer);
    const clock = /^(\d{1,4}):([0-5]\d)$/.exec(telemetry.gameClock ?? '');
    if (!clock || !Number.isFinite(telemetry.midBossRespawnAt)) return null;
    const remaining = Math.ceil(telemetry.midBossRespawnAt - Number(clock[1]) * 60 - Number(clock[2]));
    return remaining > 0 && remaining <= 60 ? Math.floor(remaining / 60) + ':' + String(remaining % 60).padStart(2, '0') : null;
}

function element(tag, text) {
    const item = document.createElement(tag);
    if (text !== undefined) item.textContent = text;
    return item;
}

function previewState(state) {
    if (!state.preview || !state.telemetry) return state;
    const sample = state.telemetry;
    const now = Date.now();
    const teams = sample.teams.map((team, side) => ({
        ...team, rejuvenatorCharges: side === 0 ? 2 : 0,
        players: team.players.map((player, index) => ({
            ...player, hpPercent: player.respawn ? 0 : [100, 72, 22, 68, 86, 33][index],
            ultimate: { unlocked: true, ready: index % 3 !== 0 },
            killStreak: player.name === sample.selected.player ? 3 : 0,
            ...(side === 0 && index < 3 ? { rejuvenator: index === 2 ? 'spent' : 'ready' } : {}),
            ...(side === 0 && index === 3 ? { purchaseHistory: [{ name: 'Extra Health', gameSeconds: 841 }] } : {}),
        })),
    }));
    const purchaseHistory = [
        { name: 'Extra Stamina', gameSeconds: 123 },
        { name: 'Extra Health', gameSeconds: 230 },
        { name: 'Fleetfoot', gameSeconds: 345 },
        { name: 'Warp Stone', gameSeconds: 586 },
        { name: 'Knockdown', gameSeconds: 764 },
    ];
    const selected = {
        ...sample.selected, stamina: 3, maxStamina: 5, ammo: 12, maxAmmo: 22,
        insecureSouls: 986, bulletShield: [{ text: '190' }], techShield: [{ text: '125' }],
        killStreak: 3, killingSpree: true, purchaseHistory,
        abilitySlots: sample.selected.abilitySlots.map((slot, index) => ({ ...slot, level: [2, 1, 0, 2][index] })),
        itemSlots: [...sample.selected.itemSlots, { name: 'Extra Stamina' }, { name: 'Extra Health' }],
    };
    return { ...state, telemetry: {
        ...sample, teams, selected, midBossTimer: '0:58',
        rift: { phase: 'warning', secondsUntil: 15, estimated: true },
        events: [
            { kind: 'urnDelivery', id: 'sample-urn', at: now - 1000, gameClock: '14:27', actor: 'Marrow',
                actorSide: 2, souls: 980, durationSeconds: 22 },
            { kind: 'kill', id: 'sample-kill', at: now, gameClock: '14:28', actor: 'Nix',
                target: 'Iona', actorSide: 3, targetSide: 2, souls: 412 },
        ],
    } };
}

function usable(value) {
    return value !== null && value !== undefined && value !== '';
}

function display(value) {
    if (value == null) return '—';
    if (typeof value === 'boolean') return value ? 'Да' : 'Нет';
    if (typeof value === 'number') return number.format(value);
    if (Array.isArray(value)) return value.length ? value.map(display).join(' · ') : 'Пусто';
    if (typeof value === 'object') return valueText(value.text ?? value.name) || JSON.stringify(value);
    return valueText(value) || '—';
}

function field(root, input) {
    const path = input.trim().replace(/\[(\d+)\]/g, '.$1').replace(/^telemetry\./, '');
    if (!/^[\w-]+(\.[\w-]+)*$/u.test(path)) return undefined;
    return path.split('.').reduce((current, key) =>
        current && typeof current === 'object' && Object.hasOwn(current, key) ? current[key] : undefined, root);
}

function fillFacts(root, entries) {
    const visible = entries.filter(([, value]) => usable(value));
    root.hidden = !visible.length;
    const signature = JSON.stringify(visible);
    if (root.dataset.signature === signature) return;
    root.dataset.signature = signature;
    root.replaceChildren(...visible.map(([label, value]) => {
        const row = element('div');
        const formatted = display(value);
        row.append(element('dt', label), element('dd', formatted));
        row.title = label + ' · ' + formatted;
        return row;
    }));
}

// SourceTV's per-player bridge modifier types correspond to the native
// weapon, magic, movement and health powerups. No guessed expiry/ownership.
const bridgeBuffTypes = Object.freeze({gun:'Weapon', casting:'Spirit', movement:'Speed', survival:'Health'});
function updatePlayerBuffs(member) {
    const root = node('player-buffs');
    if (!root) return;
    const entries = new Map();
    const buffs = member?.player?.bridgeBuffs;
    for (const buff of Array.isArray(buffs) ? buffs : []) {
        if (!Object.hasOwn(bridgeBuffTypes,buff?.kind) || !Number.isFinite(buff.secondsRemaining) || buff.secondsRemaining <= 0) continue;
        entries.set(buff.kind, Math.max(entries.get(buff.kind) ?? 0, Math.ceil(buff.secondsRemaining)));
    }
    root.hidden = !entries.size;
    const signature = JSON.stringify([...entries]);
    if (root.dataset.signature === signature) return;
    root.dataset.signature = signature;
    root.replaceChildren(...Array.from(entries, ([kind, seconds]) => {
        const chip = element('span');
        chip.className = 'hud-bridge-buff';
        chip.dataset.kind = kind;
        chip.title = bridgeBuffTypes[kind] + ': ' + seconds + 's';
        const label = element('span', bridgeBuffTypes[kind]);
        label.className = 'hud-bridge-name';
        const time = element('b', seconds + 's');
        time.className = 'hud-bridge-time';
        chip.append(label,time);
        return chip;
    }));
}

function updateShields(selected, catalog) {
    const root = node('shield-status');
    const atlas = catalog?.shieldAtlas;
    const shields = [
        ['bulletShield', 'Пулевой щит', '▰'], ['techShield', 'Спиритический щит', '✦'],
    ].filter(([key]) => Array.isArray(selected?.[key]) && selected[key].some(item => valueText(item?.text)));
    root.hidden = !shields.length;
    const signature = JSON.stringify([atlas?.image, ...shields.map(([key]) => selected[key])]);
    if (root.dataset.signature === signature) return;
    root.dataset.signature = signature;
    root.replaceChildren(...shields.map(([key, label, fallback]) => {
        const row = element('div');
        row.dataset.shield = key;
        const caption = element('dt');
        caption.setAttribute('aria-label', label);
        const glyph = element('i');
        glyph.setAttribute('aria-hidden', 'true');
        const tile = atlas?.tiles?.[key];
        if (tile && /^icons-[0-9a-f]{16}\.webp$/.test(atlas.image)) {
            glyph.style.maskImage = `url(/game-icons/${atlas.image})`;
            glyph.style.maskSize = `${atlas.columns * 100}% ${atlas.rows * 100}%`;
            glyph.style.maskPosition = `${tile[0] / Math.max(1, atlas.columns - 1) * 100}% ${tile[1] / Math.max(1, atlas.rows - 1) * 100}%`;
            glyph.className = 'atlas-glyph';
        } else glyph.textContent = fallback;
        const value = selected[key].map(item => valueText(item?.text)).filter(Boolean).join(' ');
        caption.append(glyph);
        row.append(caption, element('dd', value));
        row.title = label + ' · ' + value;
        return row;
    }));
}

function teamName(side, state) {
    const info = sides.find(([id]) => side === id);
    if (!info) return '';
    const [, key, fallback] = info;
    return valueText(state.settings?.[key + 'Name']) || fallback;
}

function expireSpentBadges(telemetry) {
    if (!telemetry?.teams?.length) {
        spentBadges.clear();
        return telemetry;
    }
    const now = Date.now();
    let expiredSelected = false;
    const teams = telemetry.teams.map(team => ({...team, players: (team.players ?? []).map(player => {
        const key = team.side + ':' + player.name;
        if (player.rejuvenator !== 'spent') {
            spentBadges.delete(key);
            return player;
        }
        if (!spentBadges.has(key)) spentBadges.set(key, now);
        // Older Panorama packages keep reporting a spent charge until the next claim.
        if (now - spentBadges.get(key) < 8000) return player;
        if (player.name === telemetry.selected?.player) expiredSelected = true;
        return {...player, rejuvenator: null};
    })}));
    const selected = expiredSelected && telemetry.selected.rejuvenator === 'spent'
        ? {...telemetry.selected, rejuvenator: null} : telemetry.selected;
    return {...telemetry, teams, selected};
}

function broadcastState(input) {
    const state = previewState(input);
    const telemetry = state.preview ? state.telemetry : expireSpentBadges(state.telemetry);
    const boss = telemetry?.midBoss;
    if (!boss || state.settings?.showObjectives === false || state.settings?.showBossNotices === false) return { ...state, telemetry };
    const announced = [
        ['midBossKilled', boss.id, boss.killedAt, boss.killedBy],
        ['rejuvenatorClaimed', boss.claimId ?? boss.id, boss.claimedAt, boss.claimedBy],
    ].filter(([, id, at, side]) => id && Number.isFinite(at) && teamName(side, state))
        .map(([kind, id, at, side]) => ({ kind, id: kind + ':' + id, at, actorSide: side, teamName: teamName(side, state) }));
    if (!announced.length) return { ...state, telemetry };
    return { ...state, telemetry: { ...telemetry, events: [...(telemetry.events ?? []), ...announced] } };
}

function paintStreak(portrait, count) {
    if (count === null) {
        if (portrait.hasAttribute('data-streak')) {
            delete portrait.dataset.streak;
            portrait.style.removeProperty('--streak-phase');
        }
        return;
    }
    if (!portrait.hasAttribute('data-streak')) {
        // The live roster can replace the portrait on a telemetry update. Keep the one-second loop in phase.
        portrait.style.setProperty('--streak-phase', `${-(performance.now() % 1000)}ms`);
    }
    if (portrait.dataset.streak !== String(count)) portrait.dataset.streak = count;
}

function updateRoster({ teams, selected }) {
    for (const [side, key] of sides) {
        const players = teams?.find(team => team.side === side)?.players ?? [];
        for (const [index, card] of Array.from(node(key + '-roster').children).entries()) {
            const player = players[index];
            if (!player) continue;
            const observed = selected?.player === player.name ? selected : undefined;
            const portrait = card.querySelector('.roster-portrait');
            paintStreak(portrait, activeKillStreak(player, observed));

            let line = card.querySelector('.roster-facts');
            if (!line) {
                line = element('span');
                line.className = 'roster-facts';
                card.append(line);
            }
            const text = valueText(player.souls);
            if (line.textContent !== text) line.textContent = text;
            const label = card.querySelector('.name');
            const name = player.displayName || player.name;
            if (label && label.title !== name) label.title = name;
        }
    }
}

function updateStamina(selected) {
    const { stamina, maxStamina } = selected ?? {};
    const known = Number.isInteger(maxStamina) && maxStamina >= 1 && maxStamina <= 16 &&
        Number.isInteger(stamina) && stamina >= 0 && stamina <= maxStamina;
    node('stamina').hidden = !known;
    if (!known) return;
    const bar = node('stamina-bar');
    if (bar.childElementCount !== maxStamina) {
        bar.replaceChildren(...Array.from({ length: maxStamina }, () => element('span')));
        bar.style.setProperty('--charges', maxStamina);
        bar.setAttribute('aria-valuemax', String(maxStamina));
    }
    bar.setAttribute('aria-valuenow', String(stamina));
    Array.from(bar.children).forEach((segment, index) => segment.toggleAttribute('data-ready', index < stamina));
}

function updateObjectives(state) {
    const { midBoss } = state.telemetry;
    const midBossTimer = bossCountdown(state.telemetry);
    const enabled = state.settings?.showObjectives !== false;
    const timer = enabled && state.settings?.showMidBossTimer !== false && usable(midBossTimer);
    node('boss-timer').hidden = !timer;
    if (timer) node('boss-time').textContent = midBossTimer;
    // The shared match-notices warning is the single rift indicator.
    node('rift-status').hidden = true;
    const winner = enabled && state.settings?.showBossResult !== false && !(midBoss?.claims?.length) && !Number.isFinite(midBoss?.claimedBy ? midBoss.claimedAt : midBoss?.killedAt) &&
        teamName(midBoss?.claimedBy ?? midBoss?.killedBy, state);
    node('boss-result').hidden = !winner;
    if (winner) {
        node('boss-label').textContent = midBoss.claimedBy ? 'Rejuvenator' : 'Мид-босса убили';
        node('boss-team').textContent = winner;
    }
    node('objectives').hidden = !timer && !winner;
}

function updateBroadcast(state, catalog) {
    updateBlockSettings(state.settings);
    if (!state.telemetry) { observedTotalSouls(null); updatePlayerBuffs(null); return; }
    updateRoster(state.telemetry);
    updateObjectives(state);
    const { selected, teams } = state.telemetry;
    const settings = state.settings ?? {};
    updateStamina(selected);
    updateShields(settings.showProtection === false ? null : selected, catalog);
    const playerPanel = node('player');
    const observed = selectedRosterMember(selected, teams ?? []);
    updatePlayerBuffs(observed);
    playerPanel.dataset.side = observed?.side ?? '';
    node('total-souls-value').textContent = display(observedTotalSouls(state.telemetry, observed));
    document.documentElement.toggleAttribute('data-critical', selected?.lowHp === true);
    if (selected?.player) {
        const player = observed?.player ?? {};
        paintStreak(node('player-portrait'), activeKillStreak(player, selected));
        const level = player.level ?? selected.level;
        const levelLabel = node('player-level');
        levelLabel.hidden = !Number.isInteger(level) || level < 1;
        if (!levelLabel.hidden) levelLabel.textContent = 'Ур. ' + level;
        fillFacts(node('protection'), settings.showProtection === false ? [] : [
            ['Невидимость', selected.invisible === true ? stealthLabels[selected.invisibility] ?? 'Включена' : ''],
        ]);
    }
    fillFacts(node('field-plates'), ['One', 'Two'].flatMap(suffix => {
        if (settings['showField' + suffix] === false) return [];
        const path = settings['field' + suffix]?.trim();
        if (!path) return [];
        const value = field(state.telemetry, path);
        return [[settings['label' + suffix]?.trim() || path, value]];
    }));
}

const labels = {
    version: 'Версия данных', gameClock: 'Время матча', midBossTimer: 'Таймер мид-босса', sampledAt: 'Время замера, мс',
    selection: 'Номер переключения камеры', kdaSource: 'Источник K/D/A', player: 'Наблюдаемый игрок',
    side: 'Команда', name: 'Имя', displayName: 'Эфирный ник', hero: 'Герой', heroId: 'ID героя', netWorth: 'Души команды',
    souls: 'Души', level: 'Уровень', kills: 'Убийства', deaths: 'Смерти', assists: 'Помощь',
    hp: 'Здоровье', maxHp: 'Максимум здоровья', hpPercent: 'Здоровье, %', regen: 'Регенерация',
    respawn: 'До возрождения', lowHp: 'Мало здоровья', killingSpree: 'Серия убийств активна', killStreak: 'Серия убийств',
    stamina: 'Выносливость', maxStamina: 'Максимум выносливости', ammo: 'Патроны', maxAmmo: 'Ёмкость магазина',
    ammoInfinite: 'Бесконечные патроны', insecureSouls: 'Незащищённые души', invisible: 'Невидимость',
    stacks: 'Стаки способности', charges: 'Заряды способности',
    invisibility: 'Тип невидимости', bulletShield: 'Пулевой щит', techShield: 'Спиритический щит',
    abilitySlots: 'Способности', itemSlots: 'Слоты предметов', abilities: 'Подписи способностей', items: 'Подписи предметов',
    loadout: 'Сборка', cooldown: 'Перезарядка, с', key: 'Клавиша', id: 'ID', image: 'Путь изображения', icon: 'Иконка',
    slot: 'Слот', text: 'Текст', index: 'Индекс', ultimate: 'Ульта', unlocked: 'Изучена', ready: 'Готова',
    purchaseHistory: 'Порядок покупок', itemPurchase: 'Покупка', itemId: 'ID предмета', gameSeconds: 'Время в матче, с',
    rejuvenator: 'Rejuvenator', rejuvenatorCharges: 'Заряды Rejuvenator', heroDamage: 'Урон по героям', lane: 'Линия', rank: 'Ранг',
    rift: 'Рифт', phase: 'Состояние', location: 'Место', estimated: 'Расчётное значение', secondsUntil: 'До появления, с',
    spawnedAt: 'Время появления, мс', midBoss: 'Мид-босс', killedAt: 'Время убийства, мс', killedBy: 'Кто убил',
    claimedBy: 'Кто забрал', claimedAt: 'Время захвата, мс', events: 'События', kind: 'Тип события',
    actor: 'Кто', target: 'Цель', actorSide: 'Команда игрока', targetSide: 'Команда цели', durationSeconds: 'Длительность, с',
    at: 'Время события, мс',
};

function flatten(value, path = '', names = []) {
    if (value !== null && typeof value === 'object' && Object.keys(value).length) {
        return Object.entries(value).flatMap(([key, child]) =>
            flatten(child, path ? path + '.' + key : key, [...names, labels[key] ?? (/^\d+$/.test(key) ? '#' + (Number(key) + 1) : key)]));
    }
    return [[path, names.join(' / '), display(value)]];
}

function setReportTable(host, data, prefix, filter) {
    const values = data == null ? [] : flatten(data, prefix).filter(row =>
        !filter || row.join(' ').toLocaleLowerCase('ru').includes(filter));
    host.hidden = !values.length;
    const signature = JSON.stringify(values);
    if (host.dataset.signature === signature) return;
    host.dataset.signature = signature;
    if (!host.firstElementChild) host.append(element('dl'));
    const list = host.firstElementChild;
    const existing = new Map(Array.from(list.children, row => [row.dataset.path, row]));
    const rows = values.map(([path, caption, value]) => {
        let row = existing.get(path);
        if (!row) {
            row = element('div');
            row.dataset.path = path;
            const term = element('dt', caption || path);
            term.append(element('code', path));
            row.append(term, element('dd'));
        }
        if (row.lastElementChild.textContent !== value) row.lastElementChild.textContent = value;
        return row;
    });
    const original = Array.from(list.children);
    if (original.length !== rows.length || rows.some((row, i) => row !== original[i])) list.replaceChildren(...rows);
}

function paintReport(state) {
    const report = node('report');
    const panes = report.querySelector('.report-panes');
    const scrollTop = panes.hidden ? Number(report.dataset.savedScrollTop || 0) : report.scrollTop;
    const { telemetry, settings, preview } = state;
    const filter = node('report-filter').value.trim().toLocaleLowerCase('ru');
    node('report-mode').hidden = !preview;
    node('report-empty').hidden = Boolean(telemetry);
    panes.hidden = !telemetry;
    if (!telemetry) {
        // A source restart may briefly clear the live frame. Keep the DOM and
        // its expansion state so reconnecting does not reset the inspector.
        report.dataset.savedScrollTop = String(scrollTop);
        node('report-no-results').hidden = true;
        return;
    }
    const { selected, teams, ...match } = telemetry;
    setReportTable(node('report-match'), telemetry ? match : null, '', filter);
    setReportTable(node('report-player'), selected, 'selected', filter);
    for (const [side, key] of sides) {
        const host = node('report-' + key);
        const index = teams?.findIndex(team => team.side === side) ?? -1;
        node('report-' + key + '-title').textContent = teamName(side, { settings });
        const color = settings?.[key + 'Color'];
        if (color) host.parentElement.style.setProperty('--accent', color);
        else host.parentElement.style.removeProperty('--accent');
        const team = teams?.[index];
        const { players = [], ...details } = team ?? {};
        const prefix = 'teams.' + index;
        if (!host.firstElementChild) host.append(element('div'));
        setReportTable(host.firstElementChild, team ? details : null, prefix, filter);
        const original = Array.from(host.querySelectorAll(':scope > details'));
        const existing = new Map(original.map(panel => [panel.dataset.player, panel]));
        const occurrences = new Map();
        const rows = players.map((player, slot) => {
            // Identity, not display alias or slot, owns the open state. A
            // roster reorder or new broadcast nickname must not collapse it.
            const identity = player._accountId ?? player.accountId ??
                player.name ?? player.hero ?? slot;
            const key = JSON.stringify([identity, (occurrences.get(identity) ?? 0)]);
            occurrences.set(identity, (occurrences.get(identity) ?? 0) + 1);
            const name = player.displayName || player.name || player.hero || String(slot + 1);
            const title = [name, player.hero].filter(Boolean).join(' · ');
            let panel = existing.get(key);
            if (!panel) {
                panel = element('details');
                panel.dataset.player = key;
                panel.append(element('summary', title), element('div'));
            } else if (panel.firstElementChild.textContent !== title) {
                panel.firstElementChild.textContent = title;
            }
            // Searching can expand additional players but must not replace
            // the user's own expanded-section preferences when cleared.
            if (filter) {
                if (!Object.hasOwn(panel.dataset, 'beforeFilter'))
                    panel.dataset.beforeFilter = panel.open ? '1' : '0';
                setReportTable(panel.lastElementChild, player, prefix + '.players.' + slot, filter);
                panel.hidden = panel.lastElementChild.hidden;
                if (!panel.hidden) panel.open = true;
            } else {
                if (Object.hasOwn(panel.dataset, 'beforeFilter')) {
                    panel.open = panel.dataset.beforeFilter === '1';
                    delete panel.dataset.beforeFilter;
                }
                panel.hidden = false;
                if (panel.open) setReportTable(panel.lastElementChild, player, prefix + '.players.' + slot, filter);
            }
            return panel;
        });
        if (original.length !== rows.length || rows.some((row, i) => row !== original[i])) {
            host.replaceChildren(host.firstElementChild, ...rows);
        }
    }
    node('report-no-results').hidden = !filter || !telemetry ||
        Array.from(node('report').querySelectorAll('dl > div')).some(row => !row.closest('[hidden]'));
    // Chromium's layout anchoring on replaced rows can change the scroll
    // position even though the view is still showing the same live match.
    report.scrollTop = scrollTop;
}

if (variant === 'minimap') {
    import('./minimap.js');
} else if (variant === 'telemetry') {
    let latest;
    let job;
    node('report').hidden = false;
    node('report').tabIndex = 0;
    node('report').style.overflowAnchor = 'none';
    const paint = () => {
        clearTimeout(job);
        job = undefined;
        if (latest) paintReport(latest);
    };
    node('report-filter').addEventListener('input', paint);
    node('report').addEventListener('toggle', event => {
        if (event.target.open) paint();
    }, true);
    window.DeadlockHUD.subscribe(state => {
        latest = previewState(state);
        job ??= setTimeout(paint, 250);
    });
} else {
    if (variant === 'player') document.querySelector('.utility-dock').prepend(node('field-plates'));
    if (variant === 'center-vitals') {
        document.documentElement.classList.add('center-vitals');
        const vitals = element('div');
        vitals.className = 'vitals-dock';
        vitals.append(node('health'), node('stamina'));
        document.querySelector('.action-bar').prepend(vitals);
    }
    startBroadcast({ transform: broadcastState, afterRender: updateBroadcast, fixedLayout: true });
}
