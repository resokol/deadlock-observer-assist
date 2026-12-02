const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs/promises');
const os=require('node:os');
const path=require('node:path');
const {openBranding,registerBranding}=require('../src/branding');
const {startService}=require('../src/live');
const {pathToFileURL}=require('node:url');
const png='iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jMbkAAAAASUVORK5CYII=';
const logo='data:image/png;base64,'+png;

test('branding stores real SQLite BLOBs, per-game libraries and exclusive side assignments across restarts',async t=>{
  const dir=await fs.mkdtemp(path.join(os.tmpdir(),'branding-test-'));
  t.after(()=>fs.rm(dir,{recursive:true,force:true}));
  let db=openBranding(dir);
  const a=db.save('cs2',{name:'Aurora',logo});
  db.save('deadlock',{name:'Aurora'});
  const b=db.save('cs2',{name:'Borealis'});
  db.assign('cs2',0,a); db.assign('cs2',1,b);
  assert.throws(()=>db.assign('dota2',1,a));
  assert.throws(()=>db.save('cs2',{name:'aurora'}));
  assert.throws(()=>db.save('dota2',{name:'Invalid',logo:'data:image/png;base64,QQ=='}));
  db.assign('cs2',1,a);
  assert.equal(db.sides('cs2').sides[0],null);
  db.close();
  assert.equal((await fs.readFile(path.join(dir,'teams.sqlite'))).subarray(0,15).toString(),'SQLite format 3');
  db=openBranding(dir);
  try {
    assert.equal(db.library('cs2').teams.length,2);
    assert.deepEqual(db.sides('deadlock').sides,[null,null]);
    assert.deepEqual(db.library('dota2').teams,[]);
    const side=db.sides('cs2').sides[1];
    const revision=path.basename(side.logoPath,'.png');
    assert.deepEqual(db.image('cs2',a,revision),Buffer.from(png,'base64'));
    db.save('cs2',{id:a,name:'Renamed'});
    assert.equal(db.sides('cs2').sides[1].logoPath,side.logoPath);
    db.save('cs2',{id:a,name:'Renamed',logo:null});
    assert.equal(db.sides('cs2').sides[1].logoPath,null);
    assert.equal(db.image('cs2',a,revision),null);
  } finally {db.close();}
});

test('team editor IPC saves and assigns logo, live HTTP exposes only the assigned public identity',async t=>{
  const dir=await fs.mkdtemp(path.join(os.tmpdir(),'branding-http-'));
  const live=await startService(dir,{port:0});
  t.after(async()=>{await live.close(); await fs.rm(dir,{recursive:true,force:true});});
  const handlers={};
  registerBranding({handle:(name,fn)=>handlers[name]=fn},dir,async()=>live);
  for(const game of ['cs2','dota2','deadlock']) {
    const url=pathToFileURL(path.resolve(__dirname,'../src/studio/branding.html'));
    url.searchParams.set('game',game);
    const frame={url:url.href},event={senderFrame:frame,sender:{mainFrame:frame}};
    const saved=await handlers['branding:save'](event,game,{name:'Test team',logo});
    await handlers['branding:assign'](event,game,0,saved.savedId);
    const data=await fetch(live.baseURL+'/branding/'+game).then(r=>r.json());
    assert.equal(data.sides[0].name,'Test team');
    assert.equal(data.sides[1],null);
    const image=await fetch(live.baseURL+data.sides[0].logoPath);
    assert.equal(image.headers.get('content-type'),'image/png');
    assert.deepEqual(Buffer.from(await image.arrayBuffer()),Buffer.from(png,'base64'));
    assert.equal((await fetch(live.baseURL+'/branding/'+game,{method:'POST'})).status,404);
    await assert.rejects(handlers['branding:list'](event,game==='cs2'?'dota2':'cs2'));
  }
});
