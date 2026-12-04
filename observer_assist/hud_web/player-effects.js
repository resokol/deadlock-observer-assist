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
    if(key!==hitContext||!enabled) {
        hitContext=key;hitIds.clear();layer.hidden=true;layer.replaceChildren();clearTimeout(hitTimer);
        // A camera cut must not replay the previous observer's queued hits.
        if(enabled&&Array.isArray(reading?.hits))for(const h of reading.hits)hitIds.add(h.id+':'+h.gameSeconds);
    }
    if(!enabled||!reading||!Array.isArray(reading.hits)||sec===null)return;
    const hitKey=h=>h.id+':'+h.gameSeconds;
    const fresh=reading.hits.filter(h=>Number.isInteger(h?.id)&&Number.isInteger(h.amount)&&h.amount>0&&
        Number.isFinite(h.gameSeconds)&&sec>=h.gameSeconds&&sec-h.gameSeconds<=0.75&&!hitIds.has(hitKey(h)));
    if(!fresh.length)return;
    for(const h of fresh)hitIds.add(hitKey(h));
    if(hitIds.size>256)hitIds=new Set([...hitIds].slice(-128));
    layer.replaceChildren(...fresh.slice(-3).map(h=>{
        const text=document.createElement('span');
        text.textContent=new Intl.NumberFormat('en-US').format(h.amount)+(h.critical===true?' CRIT':'');
        if(h.critical===true)text.dataset.critical='true';
        return text;
    }));
    layer.hidden=false;clearTimeout(hitTimer);hitTimer=setTimeout(()=>{layer.hidden=true;layer.replaceChildren();},520);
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
// The circle and logo share ONE SVG coordinate system. The previous CSS
// circle and separately positioned SVG could rasterize on different pixels,
// particularly under the 0.9-scaled broadcast dock. Center actual path
// bounds on the circle's (0,0), rather than centering the SVG element alone.
const glyphCenters = new Map();
const glyphFallback = {gun:[0,3],bulletShield:[0,1],techShield:[0,1],urn:[0,0]};
function centerGlyph(svg, kind) {
    const glyph=svg.querySelector('.effect-glyph');
    let center=glyphCenters.get(kind);
    if (!center) {
        const bounds=glyph.getBBox();
        if (bounds.width>0 && bounds.height>0) {
            center=[bounds.x+bounds.width/2,bounds.y+bounds.height/2];
            glyphCenters.set(kind,center);
        } else center=glyphFallback[kind]??[0,0];
    }
    glyph.setAttribute('transform', 'scale(0.65) translate('+(-center[0])+' '+(-center[1])+')');
}
function ring(kind) {
    const [label,color,first,second,filled] = defs[kind];
    const caption=document.createElement(kind.endsWith('Shield')?'dt':'span');
    caption.className='effect-ring';caption.style.color=color;
    caption.setAttribute('aria-label',label);
    // Inline layout also fixes installed custom HUDs that still use the
    // previous separate-CSS-border styling; size and timer stay untouched.
    Object.assign(caption.style,{border:'0',background:'transparent',padding:'0',position:'relative'});
    const svg=document.createElementNS(NS,'svg');
    svg.setAttribute('viewBox','-18 -18 36 36');
    svg.setAttribute('aria-hidden','true');
    Object.assign(svg.style,{position:'absolute',inset:'0',width:'100%',height:'100%',transform:'none',margin:'0',display:'block'});
    const circle=document.createElementNS(NS,'circle');
    circle.setAttribute('class','effect-outline');
    circle.setAttribute('cx','0');circle.setAttribute('cy','0');circle.setAttribute('r','17');
    circle.setAttribute('fill','#132323');circle.setAttribute('stroke','currentColor');
    circle.setAttribute('stroke-width','1.5');circle.setAttribute('vector-effect','non-scaling-stroke');
    const glyph=document.createElementNS(NS,'g');
    glyph.setAttribute('class','effect-glyph');glyph.dataset.kind=kind;
    for(const [d,fill] of [[first,filled && !second],[second,filled]]) {
        if (!d) continue;
        const path=document.createElementNS(NS,'path');path.setAttribute('d',d);
        path.setAttribute('fill',fill?'currentColor':'none');path.setAttribute('stroke','currentColor');
        path.setAttribute('stroke-width',kind==='movement'?'3.7':'2.4');path.setAttribute('stroke-linejoin','round');
        path.setAttribute('stroke-linecap','round');glyph.append(path);
    }
    svg.append(circle,glyph);caption.append(svg);return caption;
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
    for(const svg of root.querySelectorAll('.effect-ring svg')) centerGlyph(svg,svg.querySelector('.effect-glyph').dataset.kind);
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
    let effects=root.querySelector('#center-effects');
    if(!effects) {
        effects=document.createElement('div');effects.id='center-effects';
        for (const id of ['shield-status','player-buffs','urn-status']) {const group=node(id);if(group) effects.append(group);}
        root.append(effects);
    }
    const reading=selected?.damageReading;
    const matchClock=/^(\d{1,4}):([0-5]\d)$/.exec(telemetry?.gameClock||'');
    const whole=matchClock?Number(matchClock[1])*60+Number(matchClock[2]):null;
    const sec=whole!==null && Number.isInteger(reading?.observedGameMillis) &&
        Math.floor(reading.observedGameMillis/1000)===whole ? reading.observedGameMillis/1000 : whole;
    const usable=active && !selected.dead && settings.showDamageMeters!==false && reading &&
        ['panorama','sourcetv'].includes(reading.source) && Number.isFinite(reading.gameSeconds) &&
        sec!==null && sec>=reading.gameSeconds && sec-reading.gameSeconds<=0.75;
    const delayed=usable && sec-reading.gameSeconds>0.75;
    renderDamageHits(telemetry,selected,reading,Boolean(usable&&!delayed),sec);
    drawGroup(node('shield-status'),shields,true);
    drawGroup(node('player-buffs'),buffs);
    drawGroup(node('urn-status'),urn);
    effects.hidden=!shields.length&&!buffs.length&&!urn.length;
    root.hidden=!shields.length&&!buffs.length&&!urn.length;
}
