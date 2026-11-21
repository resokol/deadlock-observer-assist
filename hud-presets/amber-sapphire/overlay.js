import { fit, loadArt, render } from '/hud-editor/render.js';

const node = id => document.getElementById(id);
const canvas = node('canvas');
const variant = new URLSearchParams(location.search).get('variant');
const layer = {
    portrait: { type: 'player' }, roster: { type: 'roster' },
    abilities: { type: 'abilities' }, items: { type: 'items' },
};
const playerName = player => player?.name ?? '';
const value = input => typeof input === 'string' || Number.isFinite(input)
    ? (String(input).replace(/<[^>]*>/g, '').trim() || '—') : '—';
const identity = player => ({ name: playerName(player), hero: player.hero, heroId: player.heroId });
const number = new Intl.NumberFormat('ru-RU');
const healthFill = node('health-fill');
let latest;
let watched;

function write(target, text) {
    if (target.textContent !== text) target.textContent = text;
}

function roster(side, team, selected, name, visible) {
    const players = (team?.players ?? []).slice(0, 6);
    write(node(side + '-name'), name);
    write(node(side + '-souls'), value(team?.netWorth));
    write(node(side + '-kills'), value(team?.kills));
    const block = node(side + '-roster');
    block.hidden = !visible;
    if (!visible) return;
    render(block, layer.roster, { teams: [{ players: players.map(identity) }], selected }, true);
    const row = block.querySelector('.studio-roster');
    if (!row) return;
    for (const [index, card] of Array.from(row.children).entries()) {
        const player = players[index];
        const respawn = value(player.respawn);
        const down = respawn !== '—' && /\d/.test(respawn) && /[1-9]/.test(respawn);
        card.toggleAttribute('data-down', down);
        let tag = card.querySelector('.roster-value');
        if (!tag) {
            tag = document.createElement('small');
            tag.className = 'roster-value';
            card.append(tag);
        }
        write(tag, down ? respawn : value(player.souls));
    }
}

function health(selected, selection) {
    const hp = selected.hp;
    const max = selected.maxHp;
    const present = Number.isFinite(hp) && Number.isFinite(max) && max > 0;
    node('health').hidden = !present;
    if (!present) {
        watched = null;
        return;
    }
    const clampedHp = Math.min(max, Math.max(0, hp));
    const meter = node('health-track');
    meter.setAttribute('aria-valuemax', max);
    meter.setAttribute('aria-valuenow', clampedHp);
    write(node('hp'), number.format(hp));
    write(node('hp-max'), '/ ' + number.format(max));
    write(node('regen'), selected.regen ? value(selected.regen) + ' HP/с' : '');
    const current = JSON.stringify([selection, selected.player]);
    if (current !== watched) healthFill.style.transition = 'none';
    healthFill.style.transform = 'scaleX(' + clampedHp / max + ')';
    if (current !== watched) {
        healthFill.getBoundingClientRect();
        healthFill.style.removeProperty('transition');
        watched = current;
    }
}

function asAbilities(slots, loadout) {
    const abilities = Array(4).fill(null);
    for (const [index, slot] of (slots ?? []).entries()) {
        if (!slot) continue;
        const position = /^[1-4]$/.test(slot.key) ? Number(slot.key) - 1 : index;
        if (position < 4 && !abilities[position]) abilities[position] = slot;
    }
    const complete = abilities.every(Boolean);
    for (let index = 0; index < abilities.length; index++) {
        const ids = new Set((loadout ?? []).filter(entry => entry.slot === index).map(entry => entry.id));
        if (ids.size !== 1 || (abilities[index] && !complete)) continue;
        abilities[index] = { key: String(index + 1), ...abilities[index], id: ids.values().next().value };
    }
    return abilities;
}

function draw() {
    const { telemetry, settings } = latest ?? {};
    canvas.hidden = !telemetry;
    if (!telemetry) {
        watched = null;
        return;
    }
    const { selected, selection, teams = [] } = telemetry;
    const left = teams.find(team => team.side === 2);
    const right = teams.find(team => team.side === 3);
    const candidates = teams.flatMap(team => (team.players ?? [])
        .filter(player => selected?.player && playerName(player) === selected.player)
        .map(player => ({ player, side: team.side })));
    const observed = candidates.length === 1 ? candidates[0] : null;
    const scoreboard = node('scoreboard');
    scoreboard.hidden = variant === 'player';
    if (!scoreboard.hidden) {
        roster('left', left, observed?.side === 2 ? selected : null, settings?.leftName || 'Янтарные',
            settings?.showRoster !== false);
        roster('right', right, observed?.side === 3 ? selected : null, settings?.rightName || 'Сапфировые',
            settings?.showRoster !== false);
        write(node('clock'), value(telemetry.gameClock));
        const boss = value(telemetry.midBossTimer);
        node('boss').hidden = boss === '—';
        if (boss !== '—') write(node('boss'), 'Мид-босс · ' + boss);
    }
    const playerPanel = node('player');
    playerPanel.hidden = !selected?.player || variant === 'scoreboard' ||
        (settings?.showPlayer === false && variant !== 'player');
    if (playerPanel.hidden) {
        watched = null;
        return;
    }
    playerPanel.dataset.side = observed?.side ?? '';
    const player = observed?.player;
    const portraitTeam = player ? [{ players: [identity(player)] }] : [];
    render(node('portrait'), layer.portrait, { selected, teams: portraitTeam }, true);
    write(node('player-name'), selected.player);
    write(node('hero-name'), [player?.hero, player?.level != null && 'ур. ' + value(player.level)].filter(Boolean).join(' · '));
    write(node('player-souls'), value(player?.souls));
    write(node('player-kda'), [player?.kills, player?.deaths, player?.assists].map(value).join(' / '));
    health(selected, selection);
    const { loadout, abilitySlots } = selected;
    render(node('abilities'), layer.abilities, { teams: portraitTeam,
        selected: { player: selected.player, abilitySlots: asAbilities(abilitySlots, loadout) } }, true);
    render(node('items'), layer.items, { teams: portraitTeam, selected }, true);
}

function resize() { fit(canvas, document.documentElement); }

new ResizeObserver(resize).observe(document.documentElement);
resize();
window.DeadlockHUD.subscribe(state => {
    latest = state;
    draw();
});
loadArt().then(draw);
setInterval(() => loadArt().then(draw), 5000);
