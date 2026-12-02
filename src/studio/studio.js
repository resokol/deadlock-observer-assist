'use strict';

(async () => {
  const params = new URLSearchParams(location.search);
  const game = params.get('game') === 'dota2' ? 'dota2' : 'cs2';
  const stats = params.get('tool')?.toLowerCase() === 'stat';
  const cs = game === 'cs2', config = Hud.games[game], api = window.studio;
  const $ = id => document.getElementById(id);
  const node = Hud.node, names = {...Hud.labels, left:config.sides[0], right:config.sides[1],
    equipment:cs?'Активное оружие':'Предметы героя',objective:cs?'Раунд и бомба':'Фаза матча'};
  let design = Hud.defaults(game), selected = 'score', sample = true, state = null, connected = false;
  let frames = [], drag = null, writing = false, pending = null, saveError = null;
  const example = Hud.sample(game);
  let branding=null;
  window.addEventListener('teambranding',({detail})=>{branding=detail;if(!stats)board();});
  function message(text) {
    $('notice').textContent = text;
    $('notice').hidden = !text;
  }
  function signal() {
    const age = state ? Math.max(0, Math.floor((Date.now()-state.receivedAt)/1000)) : Infinity;
    $('signal').classList.toggle('fresh',connected && age < 15);
    $('signal').textContent = !connected ? 'Нет связи с приёмником' : !state ? 'Ожидание игры' :
      age < 15 ? 'Данные из игры' : 'Последний пакет · '+new Date(state.receivedAt).toLocaleTimeString('ru-RU');
  }
  document.documentElement.style.setProperty('--key',config.accent);
  $('title').textContent = stats ? 'Stat Manager' : 'HUD Manager';
  $('discipline').value = game;
  $('discipline').onchange = async () => {
    const picker = $('discipline');
    const target = picker.value;
    picker.disabled = true;
    try { await api.discipline(game, target); }
    catch (error) { message(error.message); }
    finally { picker.value = game; picker.disabled = false; }
  };
  document.title = config.name+' · '+$('title').textContent;
  $('editor').hidden = stats;
  $('statistics').hidden = !stats;
  $('setup-help').textContent = 'Нажмите «Настроить GSI», укажите папку игры и перезапустите игру. '+
    (cs ? 'Полный состав и оружие доступны в режиме наблюдателя. При скрытии штатного HUD сохраняются прицел и лента убийств.' :
     'При запуске вне менеджера добавьте -gamestateintegration в параметры запуска Dota 2 в Steam и перейдите в режим наблюдателя. Обе команды ниже переключают видимость: выполните первую один раз при видимом HUD, вторую — один раз при скрытом.');
  function action(id, handler) {
    $(id).onclick = async () => {
      $(id).disabled = true;
      try {await handler();} catch(e) {message(e.message);}
      finally {$(id).disabled = false;}
    };
  }
  action('launch-game', async () => {const result = await api.launchGame(game); message(result.message);});
  action('install', async () => {const result=await api.install(game); if(result?.message) message(result.message);});
  action('open-overlay', async () => {await api.overlay(game);});
  action('copy', async () => {await api.copyURL(game); message('URL источника для OBS скопирован.');});
  const getBlock = () => design.blocks.find(b=>b.id===selected);
  function board() {
    Hud.render($('board'),game,sample?example:state,design,{editor:true,selected,branding});
  }
  function inspector() {
    $('blocks').replaceChildren();
    for(const block of design.blocks) {
      const row=node('div','block-row'+(selected===block.id?' active':''));
      const select=node('button','',names[block.id]), visible=node('input');
      select.setAttribute('aria-pressed',String(selected===block.id));
      select.onclick=()=>{selected=block.id; inspector(); board();};
      visible.type='checkbox'; visible.checked=block.enabled;
      visible.setAttribute('aria-label','Показывать блок «'+names[block.id]+'»');
      visible.onchange=()=>{block.enabled=visible.checked; board(); save();};
      row.append(select,visible); $('blocks').append(row);
    }
    const b=getBlock();
    $('inspector-title').textContent=names[selected]+' · настройки';
    $('pos-x').value=b.x; $('pos-y').value=b.y; $('width').value=b.w; $('scale').value=Math.round(b.scale*100);
    $('accent').value=design.accent;
  }
  async function save() {
    pending=structuredClone(design);
    if(writing) return;
    writing=true; $('save-state').textContent='Сохранение…';
    while(pending) {
      const next=pending; pending=null;
      try {await api.saveLayout(game,next); saveError=null;}
      catch(e) {saveError=e; message('Ошибка сохранения макета: '+e.message);}
    }
    writing=false;
    $('save-state').textContent=saveError?'Ошибка сохранения':'Макет сохранён';
  }
  for(const [id,key] of [['pos-x','x'],['pos-y','y'],['width','w'],['scale','scale']]) {
    $(id).onchange=()=>{
      const v=$(id).valueAsNumber;
      if(Number.isFinite(v)) {
        getBlock()[key]=key==='scale'?v/100:v;
        design=Hud.layout(game,design); board(); save();
      }
      inspector();
    };
  }
  $('accent').oninput=()=>{design.accent=$('accent').value; board();};
  $('accent').onchange=save;
  for(const id of ['demo','live']) $(id).onclick=()=>{
    sample=id==='demo'; $('demo').setAttribute('aria-pressed',String(sample)); $('live').setAttribute('aria-pressed',String(!sample)); board();
  };
  $('board').onpointerdown=e=>{
    const target=e.target.closest('.hud-block');
    if(!target||e.button!==0) return;
    selected=target.dataset.id;
    const b=getBlock();
    drag={id:e.pointerId,x:e.clientX,y:e.clientY,bx:b.x,by:b.y};
    $('board').setPointerCapture(e.pointerId); inspector(); board();
  };
  $('board').onpointermove=e=>{
    if(drag?.id!==e.pointerId) return;
    const b=getBlock(), rect=$('board').getBoundingClientRect();
    const round=n=>Math.round(n*10)/10;
    b.x=round(Math.min(100-b.w,Math.max(0,drag.bx+100*(e.clientX-drag.x)/rect.width)));
    b.y=round(Math.min(95,Math.max(0,drag.by+100*(e.clientY-drag.y)/rect.height)));
    $('pos-x').value=b.x; $('pos-y').value=b.y; board();
  };
  $('board').onpointerup=e=>{
    if(drag?.id!==e.pointerId) return;
    const b=getBlock(), changed=b.x!==drag.bx||b.y!==drag.by;
    drag=null; if(changed) save();
  };
  $('board').onpointercancel=()=>{
    if(!drag) return;
    getBlock().x=drag.bx; getBlock().y=drag.by;
    drag=null; inspector(); board();
  };
  const columns = [['name','Игрок'],['team','Команда'],...(cs?[]:[['hero','Герой'],['level','Ур.']]),
    ['kills','K'],['deaths','D'],['assists','A'],['health','HP'],
    ...(cs?[['armor','Броня'],['money','Деньги'],['weapon','Оружие']]:
      [['mana','Мана'],['lastHits','LH'],['denies','DN'],['networth','Ценность'],['items','Предметы'],['abilities','Способности']])];
  function cell(p,key) {
    if(key==='abilities') return (p.abilities||[]).map(a=>Hud.abilityText(a,p.hero)).join(', ') || '—';
    if(key==='items') return p.inventory?.length ? p.inventory.map(a=>Hud.abilityText(a)).join(', ') : (p.items || []).map(Hud.clean).join(', ') || '—';
    if(key==='hero'||key==='weapon') return Hud.clean(p[key]);
    return Hud.value(p[key]);
  }
  const header=node('tr');
  for(const [,label] of columns) header.append(node('th','',label));
  $('thead').append(header);
  config.sides.forEach((side,i)=>{const o=node('option','',side);o.value=String(i);$('team').append(o);});
  $('side-a').textContent=config.sides[0]; $('side-b').textContent=config.sides[1];
  if(!cs) {$('economy').textContent='Ценность';$('economy').value='networth';}
  function filteredPlayers() {
    const team=$('team').value, key=$('sort').value;
    return (state?.players || []).filter(p=>team==='all'||Hud.side(p,game)===Number(team)).sort((a,b)=>
      key==='name'?String(a.name||'').localeCompare(String(b.name||'')):(b[key]??-Infinity)-(a[key]??-Infinity));
  }
  function table() {
    $('score-a').textContent=Hud.value(state?.score?.[0]);
    $('score-b').textContent=Hud.value(state?.score?.[1]);
    $('map').textContent=state?(cs?Hud.value(state.map):'Dota 2'):'Ожидание матча';
    $('match-detail').textContent=state ? [cs && state.round!=null?'Раунд '+state.round:Hud.phase(state.phase),Hud.clock(state.clock)].join(' · ') : '—';
    const rows=filteredPlayers();
    $('no-players').hidden=rows.length>0;
    $('no-players').textContent=state?'Нет данных игроков для выбранной команды.':'Ожидание данных игроков от GSI.';
    $('csv').disabled=!rows.length;
    const body=document.createDocumentFragment();
    for(const p of rows) {
      const tr=node('tr');
      for(const [key] of columns) tr.append(node('td','',cell(p,key)));
      body.append(tr);
    }
    $('players').replaceChildren(body);
  }
  $('team').onchange=table; $('sort').onchange=table;
  $('csv').onclick=()=>{
    const quote=s=>'"'+(/^[=+@\-\t\r]/.test(s)?"'":'')+s.replaceAll('"','""')+'"';
    const rows=[columns.map(c=>c[1]),...filteredPlayers().map(p=>columns.map(([key])=>cell(p,key)))];
    const csv=rows.map(r=>r.map(quote).join(',')).join('\r\n');
    const url=URL.createObjectURL(new Blob(['\uFEFF',csv],{type:'text/csv;charset=utf-8'}));
    const a=node('a');a.href=url;a.download=game+'-players-'+new Date().toISOString().slice(0,10)+'.csv';a.click();
    setTimeout(()=>URL.revokeObjectURL(url),2000);
  };
  function timeline() {
    let last=null;
    const moments=[];
    for(const f of frames) {
      if(!Array.isArray(f.score)||f.score.every(s=>s==null)) continue;
      const key=[f.matchId,f.map,...f.score].join('|');
      if(last!==key) {moments.push(f);last=key;}
    }
    $('history-count').textContent='Записей: '+moments.length;
    const rows=moments.reverse().map(f=>{
      const row=node('div','moment');
      row.append(node('time','',new Date(f.receivedAt).toLocaleTimeString('ru-RU')),
        node('span','',cs?[f.map,f.round!=null?'Раунд '+f.round:''].filter(Boolean).join(' · '):'Матч · '+Hud.clock(f.clock)),
        node('b','',f.score.map(Hud.value).join(' : ')));
      return row;
    });
    $('timeline').replaceChildren(...(rows.length?rows:[node('p','empty','Здесь появятся изменения счёта.')]));
  }
  if(stats) {table(); timeline();} else {inspector(); board();}
  try {
    const {baseURL} = await api.info(game);
    const origin=new URL(baseURL).origin;
    $('obs-url').textContent=origin+'/studio/overlay.html?game='+game;
    if(!stats) {design=Hud.layout(game,await api.layout(game)); inspector(); board();}
    const events=new EventSource(origin+'/'+game+'/events');
    events.onopen=()=>{connected=true; signal();};
    events.onerror=()=>{connected=false; signal();};
    events.onmessage=({data})=>{
      state=JSON.parse(data);
      signal();
      if(stats) {
        const previous=frames.at(-1);
        if(!previous || previous.matchId!==state.matchId || previous.map!==state.map || previous.score?.join()!==state.score?.join()) frames.push(state);
        if(frames.length>600) frames=frames.slice(-600);
        table(); timeline();
      } else if(!sample) board();
    };
    events.addEventListener('branding',({data})=>{
      branding={...JSON.parse(data),baseURL:origin};if(!stats)board();
    });
    events.addEventListener('layout',({data})=>{
      if(stats||writing||drag) return;
      design=Hud.layout(game,JSON.parse(data)); inspector(); board();
    });
    if(stats) {
      const res=await fetch(origin+'/'+game+'/history',{cache:'no-store'});
      if(!res.ok) throw Error('HTTP '+res.status);
      const history=await res.json();
      const merged=new Map([...history,...frames].map(f=>[f.receivedAt,f]));
      frames=Array.from(merged.values()).sort((a,b)=>a.receivedAt-b.receivedAt).slice(-600);
      const latest=frames.at(-1);
      if(latest && (!state || latest.receivedAt>state.receivedAt)) state=latest;
      table(); timeline(); signal();
    }
    setInterval(signal,5000);
    window.addEventListener('pagehide',()=>events.close(),{once:true});
  } catch(e) {signal(); message('Не удалось загрузить данные студии: '+e.message);}
})();
