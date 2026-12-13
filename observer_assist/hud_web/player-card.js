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
    const set=(id,value)=>{node(id).textContent=value??'—';};
    function row(id, enabled, cells) {
        node(id).hidden=!enabled;
        for (const [target,value] of cells) set(target,value);
        return enabled;
    }
    const live = player.matchStatus === 'live';
    const [kills, deaths, assists] = player.kda;
    const complete = [kills, deaths, assists].every(n => Number.isSafeInteger(n) && n >= 0);
    const total = complete ? kills + deaths + assists : 0;
    const result = live && total ? percent.format((kills + assists) / total)
        : {won:'100%', lost:'0%'}[player.matchStatus];
    node('current-result').title = live ? '(K + A) / (K + D + A)' : '';
    const shown = [
        row('kda-row',visible('kda')||visible('historyKda'),[
            ['kda',visible('kda')?kda:null],['history-kda',visible('historyKda')&&Number.isFinite(confirmed?.kda)?ratio.format(confirmed.kda):null]]),
        row('match-dps-row',visible('avgDps'),[['current-dps',integer(player.matchDps)],['match-dps',integer(confirmed?.avgDps)]]),
        row('damage-row',visible('avgHeroDamage'),[['current-damage',integer(player.matchHeroDamage)],['damage',integer(confirmed?.avgHeroDamage)]]),
        row('healing-row',visible('avgHeroHealing'),[['current-healing',integer(player.matchHeroHealing)],['healing',integer(confirmed?.avgHeroHealing)]]),
        row('objective-row',visible('avgObjectiveDamage'),[['current-objective',integer(player.matchObjectiveDamage)],['objective',integer(confirmed?.avgObjectiveDamage)]]),
        row('win-row',visible('winRate'),[['current-result',result],['wins',historic&&Number.isFinite(history?.winRate)?percent.format(history.winRate):null]]),
        row('sample-row',visible('matches'),[['current-match',live?'In match...':null],['matches',history?.matches!=null?integer(history.matches):null]]),
    ];
    node('card').querySelector('dl').hidden=!shown.some(Boolean);
    card.hidden = !name && !identity && !shown.some(Boolean);
}

window.DeadlockGraphic.subscribe(endpoint, render, () => { card.hidden = true; });
