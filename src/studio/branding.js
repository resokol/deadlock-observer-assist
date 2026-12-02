'use strict';

(async () => {
  const panel=document.querySelector('#branding');
  if(!panel || !window.studio?.teams) return;
  const game=new URLSearchParams(location.search).get('game');
  const sides={cs2:['CT','T'],dota2:['Radiant','Dire'],deadlock:['Amber','Sapphire']}[game];
  if(!sides) return;
  const el=(tag,content)=>{const n=document.createElement(tag);if(content)n.textContent=content;return n;};
  const field=(title,input)=>{const lbl=el('label',title);input.setAttribute('aria-label',title);lbl.append(input);return lbl;};
  const row=()=>{const r=el('div');r.className='brand-fields';return r;};
  const opt=(v,text)=>new Option(text,v);
  const title=el('h2','Команды и логотипы');
  const edit=row(), assignments=row(), library=el('select'),name=el('input'),file=el('input'),logo=el('img');
  const save=el('button','Сохранить команду'),removeLogo=el('button','Убрать логотип'),status=el('p');
  let db,dirtyLogo,processing=false;
  logo.className='team-preview';logo.alt='Логотип выбранной команды';logo.hidden=true;
  name.maxLength=64;name.placeholder='Название команды';file.type='file';file.accept='image/png,image/jpeg,image/webp';
  save.type='button';removeLogo.type='button';status.setAttribute('role','status');
  edit.append(field('Библиотека',library),field('Название',name),field('Логотип',file),logo,removeLogo,save);
  const selects=sides.map((side,i)=>{
    const selector=el('select');
    selector.onchange=()=>run(async()=>{
      db=await window.studio.assignTeam(game,i,selector.value||null);refresh(library.value);report('Стороны обновлены.');
    });
    assignments.append(field(side,selector));return selector;
  });
  const form=el('fieldset');form.append(edit,assignments);form.disabled=true;
  panel.append(title,form,status);
  function showLogo(src) {
    logo.hidden=!src;removeLogo.disabled=!src;
    if(src) logo.src=src;else logo.removeAttribute('src');
  }
  function report(msg) {status.textContent=msg;}
  function populate() {
    const team=db.teams.find(t=>t.id===library.value);
    name.value=team?.name||'';file.value='';dirtyLogo=undefined;
    showLogo(team?.logoPath?db.baseURL+team.logoPath:null);
  }
  function refresh(id) {
    library.replaceChildren(opt('','Новая команда'),...db.teams.map(t=>opt(t.id,t.name)));
    library.value=id||'';
    for(let i=0;i<2;i++) {
      selects[i].replaceChildren(opt('','Без команды'),...db.teams.map(t=>opt(t.id,t.name)));
      selects[i].value=db.sides[i]?.id||'';
    }
    populate();
    window.dispatchEvent(new CustomEvent('teambranding',{detail:{baseURL:db.baseURL,sides:db.sides}}));
  }
  async function run(task) {
    if(processing)return;
    processing=true;form.disabled=true;
    try{await task();}catch(e){report(e.message);if(db)selects.forEach((s,i)=>s.value=db.sides[i]?.id||'');}
    finally{processing=false;form.disabled=!db;}
  }
  library.onchange=populate;
  file.onchange=()=>run(async()=>{
    const chosen=file.files[0];if(!chosen)return;
    if(chosen.size>10*1024*1024)throw Error('Выберите изображение до 10 МБ.');
    if(!['image/png','image/jpeg','image/webp'].includes(chosen.type))throw Error('Выберите PNG, JPEG или WebP.');
    const bitmap=await createImageBitmap(chosen);
    try {
      const ratio=Math.min(1,256/Math.max(bitmap.width,bitmap.height)),canvas=el('canvas');
      canvas.width=Math.max(1,Math.round(bitmap.width*ratio));canvas.height=Math.max(1,Math.round(bitmap.height*ratio));
      canvas.getContext('2d').drawImage(bitmap,0,0,canvas.width,canvas.height);
      dirtyLogo=canvas.toDataURL('image/png');showLogo(dirtyLogo);report('');
    } finally {bitmap.close();}
  });
  removeLogo.onclick=()=>{dirtyLogo=null;file.value='';showLogo(null);};
  save.onclick=()=>run(async()=>{
    const team={id:library.value||null,name:name.value.trim()};
    if(dirtyLogo!==undefined)team.logo=dirtyLogo;
    db=await window.studio.saveTeam(game,team);refresh(db.savedId);report('Команда сохранена.');
  });
  await run(async()=>{db=await window.studio.teams(game);refresh('');});
})();
