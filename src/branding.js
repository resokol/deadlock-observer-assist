'use strict';

const path = require('node:path');
const fs = require('node:fs');
const {randomUUID} = require('node:crypto');
const {fileURLToPath} = require('node:url');
const games = ['deadlock','cs2','dota2'];

function validateGame(game) {
  if(!games.includes(game)) throw Error('Неизвестная дисциплина');
}

function openBranding(dataDir) {
  const {DatabaseSync} = require('node:sqlite');
  fs.mkdirSync(dataDir,{recursive:true});
  const db = new DatabaseSync(path.join(dataDir,'teams.sqlite'));
  db.exec(`
    PRAGMA foreign_keys=ON;
    CREATE TABLE IF NOT EXISTS teams (
      id TEXT PRIMARY KEY, game TEXT NOT NULL, name TEXT NOT NULL,
      logo BLOB, revision TEXT,
      UNIQUE(game,name COLLATE NOCASE), UNIQUE(game,id)
    );
    CREATE TABLE IF NOT EXISTS team_sides (
      game TEXT NOT NULL, side INTEGER NOT NULL CHECK(side IN (0,1)), team_id TEXT NOT NULL,
      PRIMARY KEY(game,side), UNIQUE(game,team_id),
      FOREIGN KEY(game,team_id) REFERENCES teams(game,id) ON DELETE CASCADE
    );
  `);
  function describe(game,row) {
    return {id:row.id,name:row.name,logoPath:row.revision?'/branding/'+game+'/logo/'+row.id+'/'+row.revision+'.png':null};
  }
  function sides(game) {
    validateGame(game);
    const result=[null,null];
    const rows=db.prepare('SELECT side,t.id,name,revision FROM teams t JOIN team_sides s ON s.team_id=t.id WHERE s.game=?').all(game);
    for(const row of rows) result[row.side]=describe(game,row);
    return {sides:result};
  }
  function library(game) {
    validateGame(game);
    const teams=db.prepare('SELECT id,name,revision FROM teams WHERE game=? ORDER BY name COLLATE NOCASE').all(game);
    return {teams:teams.map(row=>describe(game,row)),...sides(game)};
  }
  function save(game,{id=null,name,logo}={}) {
    validateGame(game);
    if(typeof name!=='string'||!name.trim()||name.trim().length>64) throw Error('Название должно содержать от 1 до 64 символов');
    name=name.trim();
    const existing=id?db.prepare('SELECT id FROM teams WHERE game=? AND id=?').get(game,id):null;
    if(id&&!existing) throw Error('Команда не найдена');
    const duplicate=db.prepare('SELECT id FROM teams WHERE game=? AND name=? COLLATE NOCASE').get(game,name);
    if(duplicate && duplicate.id!==id) throw Error('Команда с таким названием уже есть');
    let bytes=null,revision=null;
    if(logo!=null) {
      if(typeof logo!=='string'||logo.length>512000||!/^data:image\/png;base64,[A-Za-z0-9+/]+=*$/.test(logo))
        throw Error('Не удалось прочитать PNG');
      bytes=Buffer.from(logo.slice('data:image/png;base64,'.length),'base64');
      if(bytes.length<33||!bytes.subarray(0,8).equals(Buffer.from('89504e470d0a1a0a','hex'))||
          bytes.toString('ascii',12,16)!=='IHDR'||![16,20].every(offset=>bytes.readUInt32BE(offset)>0 && bytes.readUInt32BE(offset)<=256))
        throw Error('Некорректный логотип');
      revision=randomUUID();
    }
    id ||= randomUUID();
    if(!existing) db.prepare('INSERT INTO teams (id,game,name,logo,revision) VALUES(?,?,?,?,?)').run(id,game,name,bytes,revision);
    else if(logo===undefined) db.prepare('UPDATE teams SET name=? WHERE id=? AND game=?').run(name,id,game);
    else db.prepare('UPDATE teams SET name=?,logo=?,revision=? WHERE id=? AND game=?').run(name,bytes,revision,id,game);
    return id;
  }
  function assign(game,side,id) {
    validateGame(game);
    if(side!==0&&side!==1) throw Error('Неизвестная сторона');
    if(id!==null && !db.prepare('SELECT id FROM teams WHERE id=? AND game=?').get(id,game)) throw Error('Команда не найдена');
    db.exec('BEGIN IMMEDIATE');
    try {
      db.prepare('DELETE FROM team_sides WHERE game=? AND (side=? OR team_id=?)').run(game,side,id);
      if(id!==null) db.prepare('INSERT INTO team_sides(game,side,team_id) VALUES(?,?,?)').run(game,side,id);
      db.exec('COMMIT');
    } catch(e) {db.exec('ROLLBACK');throw e;}
  }
  function image(game,id,revision) {
    validateGame(game);
    const row=db.prepare('SELECT logo FROM teams WHERE game=? AND id=? AND revision=?').get(game,id,revision);
    return row?.logo ? Buffer.from(row.logo) : null;
  }
  return {library,sides,save,assign,image,close:()=>db.close()};
}

function registerBranding(ipcMain,dataDir,service) {
  const studioFiles=['index.html','branding.html'].map(name=>path.join(__dirname,'studio',name));
  const handle=(name,action)=>ipcMain.handle('branding:'+name,async(event,game,...args)=>{
    validateGame(game);
    const frame=event.senderFrame;
    if(!frame||frame!==event.sender.mainFrame) throw Error('Недоступно');
    const url=new URL(frame.url);
    if(url.protocol!=='file:'||!studioFiles.includes(fileURLToPath(url))||url.searchParams.get('game')!==game) throw Error('Недоступно');
    const live=await service(), db=live.branding();
    const result=action(db,game,...args);
    if(name!=='list') live.brandingChanged(game);
    return {...db.library(game),baseURL:live.baseURL,savedId:result||null};
  });
  handle('list',()=>null);
  handle('save',(db,game,team)=>db.save(game,team));
  handle('assign',(db,game,side,id)=>db.assign(game,side,id));
}
module.exports={openBranding,registerBranding};
