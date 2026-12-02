'use strict';

const node = id => document.getElementById(id);
const card = node('card');
const number = new Intl.NumberFormat('ru-RU');
const percent = new Intl.NumberFormat('ru-RU', {style: 'percent', maximumFractionDigits: 1});
const params = new URLSearchParams(location.search);
const endpoint = '/api/v1/stats/events?' + params;

function metric(row, output, value) {
    node(row).hidden = value == null;
    node(output).textContent = value ?? '';
    return value != null;
}

function render({player, preview, fields}) {
    if (!player) {
        card.hidden = true;
        return;
    }
    const visible = field => !fields || fields.includes(field);
    card.dataset.side = player.side;
    const name = visible('name') ? player.name : '';
    node('name').textContent = name;
    node('name').hidden = !name;
    const identity = [visible('hero') && player.hero, visible('rank') && player.rank].filter(Boolean).join(' · ');
    node('identity').textContent = identity;
    node('identity').hidden = !identity;
    node('heading').hidden = !name && !identity;
    node('preview').hidden = !preview;
    const kda = visible('kda') && player.kda.some(Number.isFinite)
        ? player.kda.map(value => Number.isFinite(value) ? number.format(value) : '—').join(' / ') : null;
    const history = player.history;
    const shown = [
        metric('kda-row', 'kda', kda),
        metric('win-row', 'wins', visible('winRate') && Number.isFinite(history?.winRate)
            ? percent.format(history.winRate) : null),
        metric('sample-row', 'matches', visible('matches') && Number.isFinite(history?.matches)
            ? number.format(history.matches) : null),
        metric('damage-row', 'damage', visible('avgHeroDamage') && Number.isFinite(history?.avgHeroDamage)
            ? number.format(history.avgHeroDamage) : null),
    ];
    card.hidden = !name && !identity && !shown.some(Boolean);
}

let match = null, heroes = null;
function paint() {
    const selected = match?.selected?.player;
    const players = (match?.teams ?? []).flatMap(team =>
        (team.players ?? []).map(player => ({...player, side: team.side})));
    const matches = selected ? players.filter(player => player.name === selected) : [];
    const player = matches.length === 1 ? matches[0] : null;
    if (player) {
        player.kda = [player.kills, player.deaths, player.assists];
        const historyTeam = heroes?.matchId === match.matchId
            ? heroes.teams?.find(team => team.side === player.side) : null;
        const identity = historyTeam?.players?.filter(entry => entry.name === player.name);
        if (identity?.length === 1) {
            player.rank = identity[0].rank;
            player.history = identity[0].history;
        }
    }
    render({player, preview: params.get('preview') === '1'});
}

const events = new EventSource(endpoint);
events.onmessage = event => { match = JSON.parse(event.data); paint(); };
events.onerror = () => { match = null; paint(); };

const historyEvents = new EventSource('/api/v1/hero-stats/events?' + params);
historyEvents.onmessage = event => { heroes = JSON.parse(event.data); paint(); };
historyEvents.onerror = () => { heroes = null; paint(); };
