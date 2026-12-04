/* Native-identity-scoped effects. Known shield amount, known duration, or
 * an explicit carrier state; no invented buff, timer, or placeholder. */
import { selectedRosterMember } from '/hud/packages/deadlock-default/signals.js';

const node = id => document.getElementById(id);
const NS = 'http://www.w3.org/2000/svg';
let hitContext=null, hitIds=new Set(), hitTimer;
function renderDamageHits(telemetry,selected,reading,enabled,sec) {
    let layer=node('damage-hit-popup');
    if(!layer){layer=document.createElement('div');layer.id='damage-hit-popup';layer.hidden=true;node('hud')?.append(layer);}
    const key=JSON.stringify([telemetry?.matchId,telemetry?.selection,selected?.player]);
    if(key!==hitContext||!enabled) {hitContext=key;hitIds.clear();layer.hidden=true;layer.replaceChildren();clearTimeout(hitTimer);}
    if(!enabled||!reading||!Array.isArray(reading.hits)||sec===null)return;
    const fresh=reading.hits.filter(h=>Number.isInteger(h?.id)&&Number.isInteger(h.amount)&&h.amount>0&&
        Number.isFinite(h.gameSeconds)&&sec>=h.gameSeconds&&sec-h.gameSeconds<=1.5&&!hitIds.has(h.id));
    if(!fresh.length)return;
    for(const h of fresh)hitIds.add(h.id);
    if(hitIds.size>256)hitIds=new Set([...hitIds].slice(-128));
    layer.replaceChildren(...fresh.slice(-3).map(h=>{
        const text=document.createElement('span');text.textContent='−'+new Intl.NumberFormat('en-US').format(h.amount);return text;
    }));
    layer.hidden=false;clearTimeout(hitTimer);hitTimer=setTimeout(()=>{layer.hidden=true;layer.replaceChildren();},700);
}
const defs = {
    bulletShield: ['Bullet shield', '#efc65f','M-12 -13H12V1Q10 10 0 15Q-10 10 -12 1Z','M-7 -5H7M-7 0H7M-5 5H5'],
    techShield: ['Spirit shield','#e5a5eb','M-12 -13H12V1Q10 10 0 15Q-10 10 -12 1Z','M0 -9L3 -2L10 0L3 3L0 10L-3 3L-10 0L-3 -2Z',true],
    gun:['Weapon','#f4bc5b','M-14 -7H11L14 -1H4L1 4H-3L-6 13H-13L-10 1H-14Z',null,true],
    casting:['Spirit','#cc9afa','M0 -15L4 -4L15 0L4 4L0 15L-4 4L-15 0L-4 -4Z',null,true],
    movement:['Speed','#7bded9','M-12 -12L0 0L-12 12M0 -12L12 0L0 12'],
    survival:['Health','#9bdd89','M-5 -14H5V-5H14V5H5V14H-5V5H-14V-5H-5Z',null,true],
    urn:['Urn','#f0df96','M-12 -14H12M-8 -14V-9Q-17 -3 -13 7Q-10 13 0 14Q10 13 13 7Q17 -3 8-9V-14M-9 14H9'],
};
function ring(kind) {
    const [label,color,first,second,filled] = defs[kind];
    const caption=document.createElement(kind.endsWith('Shield')?'dt':'span');
    caption.className='effect-ring';caption.style.color=color;
    caption.setAttribute('aria-label',label);
    const svg=document.createElementNS(NS,'svg');
    // Center the actual path bounds, not an asymmetric nominal icon box.
    const offsetY=kind==='gun'?3:kind.endsWith('Shield')?1:kind==='urn'?-1:0;
    svg.setAttribute('viewBox',`-18 ${-18+offsetY} 36 36`);svg.setAttribute('aria-hidden','true');
    for(const [d,fill] of [[first,filled && !second],[second,filled]]) {
        if (!d) continue;
        const path=document.createElementNS(NS,'path');path.setAttribute('d',d);
        path.setAttribute('fill',fill?'currentColor':'none');path.setAttribute('stroke','currentColor');
        path.setAttribute('stroke-width',kind==='movement'?'3.7':'2.4');path.setAttribute('stroke-linejoin','round');
        path.setAttribute('stroke-linecap','round');svg.append(path);
    }
    caption.append(svg);return caption;
}
function drawGroup(root,entries,shield=false) {
    if (!root) return;
    root.hidden=!entries.length;
    const signature=JSON.stringify(entries);
    if(root.dataset.signature===signature) return;
    root.dataset.signature=signature;
    root.replaceChildren(...entries.map(([kind,value])=>{
        const [label,color]=defs[kind];
        const badge=document.createElement(shield?'div':'span');badge.className='effect-badge'+(!shield&&kind!=='urn'?' hud-bridge-buff':'');
        badge.dataset[shield?'shield':'kind']=kind;badge.style.setProperty('--effect-color',color);
        badge.title=label+' · '+value;
        const figure=ring(kind);
        const amount=document.createElement(shield?'dd':'b');amount.className='effect-value'+(!shield&&kind!=='urn'?' hud-bridge-time':'');
        amount.textContent=value;
        badge.append(figure,amount);return badge;
    }));
}
export function renderPlayerEffects(state) {
    const root=node('health-effects');if(!root) return;
    const telemetry=state?.telemetry,settings=state?.settings??{};
    const selected=telemetry?.selected, member=selectedRosterMember(selected,telemetry?.teams??[]);
    const active=Boolean(selected?.player && !telemetry?.matchEnded && !telemetry?.cameraSwitching &&
        !telemetry?.frameHeld && settings.showHealth!==false);
    const shields=[];
    if(active && settings.showProtection!==false) for(const key of ['bulletShield','techShield']) {
        const value=(Array.isArray(selected[key])?selected[key]:[]).map(item=>item?.text)
            .filter(v=>typeof v==='string'&&v.trim() || Number.isFinite(v)&&v>0).filter(v=>!/^0(?:\.0+)?$/.test(String(v).trim())).join(' ');
        if(value) shields.push([key,value]);
    }
    const buffMap=new Map();
    if(active) for(const buff of Array.isArray(member?.player?.bridgeBuffs)?member.player.bridgeBuffs:[]) {
        if(!['gun','casting','movement','survival'].includes(buff?.kind)||!Number.isFinite(buff.secondsRemaining)||buff.secondsRemaining<=0) continue;
        buffMap.set(buff.kind,Math.max(buffMap.get(buff.kind)??0,Math.ceil(buff.secondsRemaining)));
    }
    const buffs=['gun','casting','movement','survival'].filter(k=>buffMap.has(k)).map(k=>[k,buffMap.get(k)+'s']);
    const duration=member?.player?.urnCarriedSeconds;
    const urn=active && member?.player?.carryingUrn===true ? [['urn',Number.isInteger(duration)&&duration>=0
        ? Math.floor(duration/60)+':'+String(duration%60).padStart(2,'0'):'URN']] : [];
    // The two combat meters share the shield/buff ring style but start at
    // the left edge of the HP track; no separate player-card modification.
    let effects=root.querySelector('#center-effects');
    if(!effects) {
        effects=document.createElement('div');effects.id='center-effects';
        for (const id of ['shield-status','player-buffs','urn-status']) {const group=node(id);if(group) effects.append(group);}
        root.append(effects);
    }
    let damage=root.querySelector('#damage-effects');
    if(!damage) {
        damage=document.createElement('div');damage.id='damage-effects';damage.hidden=true;
        root.prepend(damage);
    }
    const reading=selected?.damageReading;
    const matchClock=/^(\d{1,4}):([0-5]\d)$/.exec(telemetry?.gameClock||'');
    const sec=matchClock?Number(matchClock[1])*60+Number(matchClock[2]):null;
    const usable=active && !selected.dead && settings.showDamageMeters!==false && reading &&
        ['panorama','sourcetv'].includes(reading.source) && Number.isFinite(reading.gameSeconds) &&
        sec!==null && sec>=reading.gameSeconds && sec-reading.gameSeconds<=(reading.source==='sourcetv'?7:2);
    const delayed=usable && sec-reading.gameSeconds>2;
    renderDamageHits(telemetry,selected,reading,Boolean(usable&&!delayed),sec);
    const values=active && !selected.dead && settings.showDamageMeters!==false ? [
        ['DMG',usable?reading.damage15:null,'#d6a9ff'],
        ['DPS',usable?reading.dps:null,'#f3cb75'],
    ].map(([label,v,color])=>[label,Number.isFinite(v)&&v>=0?v:null,color]):[];
    damage.hidden=!values.length;
    const signature=JSON.stringify([values,delayed]);
    if(damage.dataset.signature!==signature) {
        damage.dataset.signature=signature;
        damage.replaceChildren(...values.map(([label,value,color])=>{
            const badge=document.createElement('span');badge.className='effect-badge damage-badge';
            badge.style.setProperty('--effect-color',color);
            badge.title=label==='DMG'?'Hero damage · last 15 seconds (sampled): '+value:'Damage per second: '+value;
            const caption=document.createElement('span');caption.className='effect-ring damage-label';caption.textContent=label;
            const text=document.createElement('b');text.className='effect-value';
            // Large values are compact, but exact values remain available via title.
            text.textContent=value===null?'—':(delayed?'~':'')+new Intl.NumberFormat('en-US',{notation:value>=10000?'compact':'standard',maximumFractionDigits:1}).format(value);
            if(value===null) badge.title=label+' · No current measured data';
            else if(delayed) badge.title+=' · delayed SourceTV sample';
            badge.append(caption,text);
            return badge;
        }));
    }
    drawGroup(node('shield-status'),shields,true);
    drawGroup(node('player-buffs'),buffs);
    drawGroup(node('urn-status'),urn);
    effects.hidden=!shields.length&&!buffs.length&&!urn.length;
    root.hidden=!shields.length&&!buffs.length&&!urn.length&&!values.length;
}
