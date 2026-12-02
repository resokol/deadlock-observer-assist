'use strict';

window.Hud = (() => {
  const games = {
    cs2: {name: 'Counter-Strike 2', short: 'CS2', sides: ['CT', 'T'], accent: '#e5b35e'},
    dota2: {name: 'Dota 2', short: 'DOTA', sides: ['Radiant', 'Dire'], accent: '#afcda2'}
  };
  const labels = {
    score: 'Счёт и время', left: 'Состав первой команды', right: 'Состав второй команды',
    focus: 'Игрок в фокусе', objective: 'Событие матча', equipment: 'Снаряжение', abilities: 'Способности героя', networth: 'Ценность героев'
  };
  const clamp = (v, min, max, fallback) => Number.isFinite(v) ? Math.min(max, Math.max(min, v)) : fallback;
  const value = v => v == null || v === '' ? '—' : String(v);
  function node(tag, className, content) {
    const n = document.createElement(tag);
    if (className) n.className = className;
    if (content != null) n.textContent = content;
    return n;
  }
  function defaults(game) {
    const positions = game==='cs2' ? [
      ['score', 34, 3, 32], ['left', 2, 48, 20], ['right', 78, 48, 20],
      ['focus', 34, 78, 32], ['objective', 35, 15, 30], ['equipment', 34, 90, 32]
    ] : [
      ['score', 34, 2, 32], ['left', 2, 3, 21], ['right', 77, 3, 21],
      ['objective', 37, 13, 26], ['networth', 77, 41, 21], ['focus', 43, 74, 34],
      ['equipment', 43, 84, 34], ['abilities', 43, 91, 48]
    ];
    const blocks = positions.map(([id,x,y,w]) => ({id,x,y,w,enabled:true,scale:1}));
    return {version:1,accent:games[game].accent,blocks};
  }
  function layout(game, saved) {
    const base = defaults(game);
    if (typeof saved?.accent === 'string' && /^#[\da-f]{6}$/i.test(saved.accent)) base.accent = saved.accent;
    for (const b of base.blocks) {
      const row = Array.isArray(saved?.blocks) && saved.blocks.find(other => other?.id === b.id);
      if (!row) continue;
      b.w = clamp(row.w, 12, 72, b.w);
      b.x = clamp(row.x, 0, 100-b.w, b.x);
      b.y = clamp(row.y, 0, 95, b.y);
      b.scale = clamp(row.scale, 0.6, 1.8, 1);
      b.enabled = row.enabled !== false;
    }
    return base;
  }
  function side(player, game) {
    const t = String(player?.team ?? '').toLowerCase();
    if (['ct','counter-terrorist','counter-terrorists','radiant','team2','goodguys','dota_team_goodguys'].includes(t)) return 0;
    if (['t','terrorist','terrorists','dire','team3','badguys','dota_team_badguys'].includes(t)) return 1;
    if (t === '2') return game === 'cs2' ? 1 : 0;
    if (t === '3') return game === 'cs2' ? 0 : 1;
    return -1;
  }
  function clock(seconds) {
    if (seconds == null || !Number.isFinite(Number(seconds))) return '—';
    const n = Math.floor(Math.abs(seconds));
    return (seconds < 0 ? '−' : '')+Math.floor(n/60)+':'+String(n%60).padStart(2,'0');
  }
  const clean = s => value(s).replace(/^(npc_dota_hero_|item_|weapon_)/,'').replaceAll('_',' ');
  function sample(game) {
    const cs = game === 'cs2';
    const names = cs ? ['orbit','north','mira','drift','bloom','vault','mist','atlas','rush','ice'] :
      ['luna','wave','opal','tower','rift','spark','ivy','echo','sol','nova'];
    const heroes = ['Luna','Kunkka','Mars','Hoodwink','Oracle','Ursa','Puck','Axe','Rubick','Lich'];
    const players = names.map((name,i) => ({
      id:String(i), name, team:games[game].sides[i>=5?1:0], health:cs?100-i*6:1250-i*77,
      maxHealth:cs?100:1600, armor:cs?100:null, kills:12-i, deaths:i+2, assists:i+1,
      money:4300-i*200, networth:10300-i*510, level:16-i, hero:cs?null:heroes[i],
      weapon:cs?(i<5?'M4A1-S':'AK-47'):null, items:cs?[]:['Power Treads','Magic Wand'],
      mana:640-i*31,maxMana:820,lastHits:135-i*11,denies:8-i%6,alive:true,
      abilities:cs?[]:[{name:'luna_lucent_beam',level:4,cooldown:3},{name:'luna_eclipse',level:2,cooldown:0}],
      inventory:cs?[]:[{name:'item_power_treads',cooldown:0},{name:'item_magic_wand',charges:7}]
    }));
    return {score:cs?[8,6]:[18,12],clock:cs?72:1437,round:15,phase:cs?'live':'DOTA_GAMERULES_STATE_GAME_IN_PROGRESS',map:cs?'de_ancient':'dota',players,focusId:'0',bomb:cs?'planted':null,bombTimer:cs?32:null};
  }
  function phase(v) {
    const lookup = {live:'Раунд идёт',freezetime:'Закупка',over:'Раунд завершён',warmup:'Разминка',intermission:'Перерыв',gameover:'Матч завершён',
      DOTA_GAMERULES_STATE_GAME_IN_PROGRESS:'Матч идёт',DOTA_GAMERULES_STATE_PRE_GAME:'До выхода крипов',
      DOTA_GAMERULES_STATE_HERO_SELECTION:'Выбор героев',DOTA_GAMERULES_STATE_POST_GAME:'Матч завершён',
      planted:'Бомба установлена',defused:'Бомба обезврежена',exploded:'Бомба взорвана',planting:'Установка бомбы',defusing:'Обезвреживание'};
    return lookup[v] || clean(v).replace(/^DOTA GAMERULES STATE /,'');
  }
  function abilityText(entry,hero) {
    let name=clean(entry.name);
    const prefix=hero ? clean(hero)+' ' : '';
    if(prefix && name.toLowerCase().startsWith(prefix.toLowerCase())) name=name.slice(prefix.length);
    return name+(entry.level!=null?' '+entry.level:'')+(entry.charges>0?' ×'+entry.charges:'')+(entry.cooldown>0?' ('+Math.ceil(entry.cooldown)+' с)':'');
  }
  function focus(state) {
    return state.players?.find(p=>state.focusId != null && String(p.id) === String(state.focusId));
  }
  function render(board,game,state,design,{editor=false,selected=null,branding=null}={}) {
    board.replaceChildren();
    board.style.setProperty('--accent',design.accent);
    if (!state && !editor) return;
    state ||= {players:[]};
    const players=state.players || [], cs=game==='cs2', sides=games[game].sides, p=focus(state);
    for(const block of design.blocks.filter(b=>b.enabled)) {
      const box=node('div','hud-block hud-'+block.id+(editor && selected===block.id?' selected':''));
      box.dataset.id=block.id;
      Object.assign(box.style,{left:block.x+'%',top:block.y+'%',width:block.w+'%'});
      box.style.setProperty('--font-scale',block.scale);
      if(editor) {box.title=labels[block.id]; box.setAttribute('aria-label',labels[block.id]);}
      const label=t=>node('span','hud-label',t);
      const teamLabel=idx=>{
        const team=branding?.sides?.[idx],wrap=node('span','hud-team');
        if(team?.logoPath && branding.baseURL) {
          const image=node('img','hud-team-logo');
          image.alt='';image.src=branding.baseURL+team.logoPath;wrap.append(image);
        }
        wrap.append(label(team?.name||sides[idx]));return wrap;
      };
      const field=(k,v)=>{const a=node('div','hud-field');a.append(label(k),node('b','',value(v)));return a;};
      if(block.id==='score') {
        const strip=node('div','hud-score-strip');
        strip.append(teamLabel(0),node('b','score-number',value(state.score?.[0])),node('strong','hud-clock',clock(state.clock)),node('b','score-number',value(state.score?.[1])),teamLabel(1));
        box.append(strip);
      } else if(block.id==='left'||block.id==='right') {
        const idx=block.id==='right'?1:0;
        box.append(teamLabel(idx));
        const team=players.filter(row=>side(row,game)===idx);
        for(const row of team.slice(0,5)) {
          const line=node('div','hud-roster-row');
          line.append(node('b','',value(row.name)), node('span','',cs?value(row.health)+' HP':clean(row.hero)));
          const ratio=row.maxHealth>0 ? row.health/row.maxHealth : cs && row.health!=null ? row.health/100 : 0;
          line.style.setProperty('--hp',clamp(ratio*100,0,100,0)+'%');
          if(row.alive===false) line.classList.add('eliminated');
          box.append(line);
        }
        if(!team.length) box.append(node('div','hud-missing','Нет данных о составе'));
      } else if(block.id==='networth') {
        box.append(label('Ценность героев'));
        const ranked=players.filter(row=>Number.isFinite(row.networth)).sort((a,b)=>b.networth-a.networth).slice(0,5);
        for(const row of ranked) {
          const line=node('div','hud-rank');
          line.append(node('b','',clean(row.hero||row.name)),node('span','',row.networth.toLocaleString('ru-RU')));
          box.append(line);
        }
        if(!ranked.length) box.append(node('div','hud-missing','Нет данных о ценности'));
      } else if(block.id==='focus') {
        box.append(label(cs?'Игрок в фокусе':'Герой в фокусе'),node('strong','hud-name',cs?value(p?.name):p?clean(p.hero)+' · '+value(p.name):'—'));
        const line=node('div','hud-fields');
        line.append(field('HP',p?.health), field(cs?'Броня':'Мана',cs?p?.armor:p?.mana), field('K / D / A', [p?.kills,p?.deaths,p?.assists].map(value).join(' / ')));
        box.append(line);
      } else if(block.id==='objective') {
        const title=cs?(state.round!=null?'Раунд '+state.round:'Раунд'):(state.map==='dota'?'Dota 2':value(state.map));
        const bombActive=cs && ['planted','defusing','planting'].includes(state.bomb);
        if(bombActive) box.classList.add('hud-bomb');
        box.append(label(title),node('b','',phase(cs && state.bomb ? state.bomb : state.phase)));
        if(bombActive && state.bombTimer!=null) box.append(node('strong','hud-countdown',clock(state.bombTimer)));
      } else {
        const spells = block.id==='abilities';
        const details = spells ? p?.abilities : p?.inventory;
        const itemList=cs ? clean(p?.weapon) : details?.length ? details.map(entry=>abilityText(entry,spells?p?.hero:null)).join(' · ') :
          spells ? '' : (p?.items||[]).map(clean).join(' · ');
        box.append(label(spells?'Способности':cs?'Оружие':'Предметы'),node('b','',itemList||'—'));
      }
      board.append(box);
    }
  }
  return {games,labels,defaults,layout,side,clock,clean,abilityText,sample,phase,render,node,value};
})();
