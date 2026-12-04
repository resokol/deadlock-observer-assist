'use strict';

const node = id => document.getElementById(id);
const card = node('card');
const number = new Intl.NumberFormat('ru-RU');
const percent = new Intl.NumberFormat('ru-RU', {style: 'percent', maximumFractionDigits: 1});
const params = new URLSearchParams(location.search);
if (params.get('observer') === '1') document.documentElement.classList.add('observer-overlay');
const endpoint = '/api/v1/player-card/events?' + params;

function metric(row, output, value) {
    node(row).hidden = value == null;
    node(output).textContent = value ?? '';
    return value != null;
}

function render(snapshot) {
    window.DeadlockPalette.apply(snapshot);
    const {player, preview, fields, tournamentName, hudPackage, hudVariant} = snapshot;
    const battle=/^battle-report(?:-emd|-stock(?:-[0-9]{1,8})?)?$/.test(hudPackage ?? '');
    document.documentElement.classList.toggle('battle-report-dock', battle);
    document.documentElement.classList.toggle('center-vitals', battle && hudVariant === 'center-vitals');
    document.documentElement.classList.toggle('has-health-effects', snapshot.healthEffectsVisible === true);
    document.documentElement.classList.toggle('no-health', snapshot.healthVisible === false);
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
    node('tournament').textContent = tournamentName ?? '';
    node('tournament').hidden = !tournamentName;
    const kda = visible('kda') && player.kda.some(Number.isFinite)
        ? player.kda.map(value => Number.isFinite(value) ? number.format(value) : '—').join(' / ') : null;
    const history = player.history;
    const confirmed=history?.confirmedStats;
    const historic=Number.isFinite(history?.matches)&&history.matches>0;
    const integer=value=>Number.isFinite(value)?number.format(Math.round(value)):null;
    const ratio=new Intl.NumberFormat('ru-RU',{maximumFractionDigits:2});
    const dps=historic?confirmed?.avgDps:player.matchDps;
    const damage=historic?(confirmed?confirmed.avgHeroDamage:history?.avgHeroDamage):player.matchHeroDamage;
    node('dps-label').textContent=historic?'Средний DPS · турнир':'DPS · текущий матч';
    node('damage-label').textContent=historic?'Средний урон · турнир':'Урон · текущий матч';
    const shown = [
        metric('kda-row', 'kda', kda),
        metric('history-kda-row','history-kda',visible('historyKda')&&Number.isFinite(confirmed?.kda)?ratio.format(confirmed.kda):null),
        metric('match-dps-row','match-dps',visible('avgDps')?integer(dps):null),
        metric('win-row', 'wins', visible('winRate') && Number.isFinite(history?.winRate)
            ? percent.format(history.winRate) : null),
        metric('sample-row', 'matches', visible('matches') && Number.isFinite(history?.matches)
            ? number.format(history.matches) : null),
        metric('damage-row','damage',visible('avgHeroDamage')?integer(damage):null),
        metric('healing-row','healing',visible('avgHeroHealing')?integer(confirmed?.avgHeroHealing):null),
        metric('objective-row','objective',visible('avgObjectiveDamage')?integer(confirmed?.avgObjectiveDamage):null),
    ];
    card.hidden = !name && !identity && !shown.some(Boolean);
}

window.DeadlockGraphic.subscribe(endpoint, render, () => { card.hidden = true; });
