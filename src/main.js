const {findExecutable,valid}=require('./discovery');
const {app,BrowserWindow,ipcMain,dialog,shell,net}=require('electron');
const fs=require('node:fs/promises'), path=require('node:path'), {spawn,execFile}=require('node:child_process'), {promisify}=require('node:util');
const exec=promisify(execFile); let win,db,workspaces,hudSession; let closeAfterHud = false; const busy=new Set(); let queue=Promise.resolve();
const repo='resokol/deadlock-hud-manager-releases';
const seeds=[['HUD','v','0.4.19'],['POV','dpm-v','2.8.14'],['Stat','dsm-v','1.0.12']].map(([n,p,v])=>({id:n,name:`Deadlock ${n} Manager`,repo,type:'exe',prefix:p,asset:`Deadlock-${n}-Manager-Setup-`,fallback:`https://github.com/${repo}/releases/download/${p}${v}/Deadlock-${n}-Manager-Setup-${v}.exe`,fallbackVersion:v}));
const root=()=>path.join(app.getPath('userData'),'apps'); const file=()=>path.join(app.getPath('userData'),'library.json');
const save=()=>{const snapshot=JSON.stringify(db,null,2);queue=queue.catch(()=>{}).then(async()=>{await fs.writeFile(file()+'.tmp',snapshot);await fs.rename(file()+'.tmp',file())});return queue};
const get=id=>{const a=db.find(x=>x.id===id);if(!a)throw Error('Приложение не найдено');return a};
async function api(p){const r=await net.fetch('https://api.github.com/'+p,{headers:{Accept:'application/vnd.github+json','User-Agent':'Personal-GitHub-Launcher'},signal:AbortSignal.timeout(20000)});if(!r.ok){const limited=r.status===429 || (r.status===403 && r.headers.get('x-ratelimit-remaining')==='0');throw Error('GitHub HTTP '+r.status+(limited?' (лимит запросов)':''));}return r.json()}
const {isManager, knownRelease, createManagerCatalog} = require('./manager-releases');
const managerCatalog = createManagerCatalog(api);
async function refresh(a){
  if (isManager(a)) {
    const {offline, reason, ...release} = await managerCatalog(a);
    Object.assign(a, release);
    await save();
    return {...a, offline:Boolean(offline), reason};
  }
  const info=await api('repos/'+a.repo);a.description=info.description||'';a.avatar=info.owner?.avatar_url;let releases=await api('repos/'+a.repo+'/releases?per_page=100');const re=a.prefix?new RegExp('^'+a.prefix.replace(/[.*+?^${}()|[\]\\]/g,'\\$&')+'[0-9]'):null;const rel=releases.find(r=>!r.draft&&!r.prerelease&&(!re||re.test(r.tag_name))&&(['python','node'].includes(a.type)||r.assets.some(x=>(!a.asset||x.name.startsWith(a.asset))&&x.name.toLowerCase().endsWith(a.type==='exe'?'.exe':'.zip'))));if(rel){a.latest=rel.tag_name;a.notes=rel.body||'';a.url=['python','node'].includes(a.type)?rel.zipball_url:rel.assets.find(x=>(!a.asset||x.name.startsWith(a.asset))&&x.name.toLowerCase().endsWith(a.type==='exe'?'.exe':'.zip')).browser_download_url}else if(['python','node'].includes(a.type)){const c=await api('repos/'+a.repo+'/commits/'+encodeURIComponent(info.default_branch));a.latest=c.sha;a.url='https://api.github.com/repos/'+a.repo+'/zipball/'+c.sha}else if(a.fallback){a.latest=a.prefix+a.fallbackVersion;a.url=a.fallback}else{throw Error('Подходящий релиз не найден')}await save();return a}
function notify(id,message){if(!win || win.isDestroyed())return;win.webContents.send('progress',{id,message})}
const {downloadFile, runInstaller} = require('./transfer');
function installProgress(id, title, state) {
  if (win && !win.isDestroyed()) win.webContents.send('progress', {id, title, ...state});
}
async function run(cmd,args,cwd,id){return new Promise((resolve,reject)=>{const p=spawn(cmd,args,{cwd,windowsHide:true,stdio:['ignore','pipe','pipe']});p.stdout.on('data',b=>notify(id,b.toString().slice(-500)));p.stderr.on('data',b=>notify(id,b.toString().slice(-500)));p.on('error',reject);p.on('exit',code=>code===0?resolve():reject(Error('Код завершения '+code)))})}
async function install(a) {
  if (busy.has(a.id)) throw Error('Уже выполняется');
  busy.add(a.id);
  const report = state => installProgress(a.id, a.name, state);
  try {
    report({stage:'metadata'});
    let selected;
    if (isManager(a)) {
      selected = knownRelease(a);
      if (!selected.verifiedRelease) selected = await managerCatalog(a);
      if (selected.verifiedRelease?.tag !== selected.latest) {
        throw Error('Нет контрольной суммы официального установщика. Повторите проверку обновлений.');
      }
    } else {
      selected = {...await refresh(a)};
    }
    const answer = await dialog.showMessageBox(win,{type:'warning',buttons:['Отмена','Продолжить'],defaultId:0,cancelId:0,message:'Установить '+a.name+'?',detail:'Будет скачан код из '+a.repo+' и выполнен установщик или команды зависимостей. Продолжайте только если доверяете автору.'});
    if (answer.response !== 1) { report({stage:'cancelled'}); return; }
    const dir = path.join(root(), a.id);
    await fs.mkdir(dir, {recursive:true});
    const dest = path.join(dir, a.type === 'exe' ? 'setup.exe' : 'archive.zip');
    await downloadFile(selected.url, dest, {request:net.fetch.bind(net), report, ...selected.verifiedRelease});
    if (a.type === 'exe') {
      await runInstaller(dest, isManager(a) && a.id === 'HUD' ? ['/SILENT','/NORESTART'] : [], report);
      a.launchPath = await findExecutable(a) || null;
    } else {
      report({stage:'unpack'});
      const stage = await fs.mkdtemp(path.join(dir, 'version-'));
      const escapePath = value => "'" + value.replace(/'/g, "''") + "'";
      await run('powershell.exe', ['-NoProfile','-NonInteractive','-Command',
        `Expand-Archive -LiteralPath ${escapePath(dest)} -DestinationPath ${escapePath(stage)} -Force`], dir, a.id);
      const entries = await fs.readdir(stage, {withFileTypes:true});
      const cwd = entries.length === 1 && entries[0].isDirectory() ? path.join(stage, entries[0].name) : stage;
      if (a.type === 'python') {
        report({stage:'dependencies'});
        await run('py', ['-3','-m','venv','.venv'], cwd, a.id);
        const py = path.join(cwd, '.venv','Scripts','python.exe');
        if (await exists(path.join(cwd, 'requirements.txt'))) await run(py, ['-m','pip','install','-r','requirements.txt'], cwd, a.id);
        else if (await exists(path.join(cwd, 'pyproject.toml'))) await run(py, ['-m','pip','install','.'], cwd, a.id);
      }
      if (a.type === 'node') {
        report({stage:'dependencies'});
        const command = await exists(path.join(cwd, 'package-lock.json')) ? 'npm ci' : 'npm install';
        await run('cmd.exe', ['/d','/s','/c',command], cwd, a.id);
      }
      a.cwd = cwd;
    }
    a.installed = selected.latest;
    await save();
    report({stage:'done'});
  } catch (error) {
    report({stage:'failed', detail:error.message});
    throw error;
  } finally { busy.delete(a.id); }
}
async function exists(p){try{await fs.access(p);return true}catch{return false}}
async function launch(a, integrated=false){if(busy.has(a.id))throw Error('Дождитесь завершения операции');if(!a.installed)throw Error('Сначала установите приложение');if(a.id==='HUD' && hudSession.active()){closeAfterHud=false;hudSession.raise();return;}if(a.type==='python'){const target=path.resolve(a.cwd,a.entry||'main.py');if(!target.startsWith(a.cwd+path.sep))throw Error('Некорректный путь');spawn(path.join(a.cwd,'.venv','Scripts','python.exe'),[target],{cwd:a.cwd,detached:true,stdio:'ignore'}).on('error',e=>notify(a.id,e.message)).unref()}else if(a.type==='node'){spawn('cmd.exe',['/d','/s','/c','npm start'],{cwd:a.cwd,detached:true,stdio:'ignore'}).on('error',e=>notify(a.id,e.message)).unref()}else{if(!await valid(a.launchPath)){a.launchPath=a.type==='exe'?await findExecutable(a):null;if(a.launchPath)await save();}if(!a.launchPath){const r=await dialog.showOpenDialog(win,{title:'Не удалось автоматически найти '+a.name,properties:['openFile'],defaultPath:a.cwd||path.join(process.env.LOCALAPPDATA||app.getPath('home'),'Programs'),filters:[{name:'Приложение',extensions:['exe']}]});if(r.canceled)return;if(!await valid(r.filePaths[0])||path.resolve(r.filePaths[0]).toLowerCase()===path.resolve(process.execPath).toLowerCase())throw Error('Выберите EXE самого приложения, а не установщик или лаунчер');a.launchPath=r.filePaths[0];await save()}if(path.resolve(a.launchPath).toLowerCase()===path.resolve(process.execPath).toLowerCase()){a.launchPath=null;await save();throw Error('Сохранён путь к самому лаунчеру. Нажмите Запустить повторно.')}if(isManager(a) && a.id==='HUD'){
  try { return await hudSession.open(a.launchPath); }
  catch (error) {
    if (integrated || error.code !== 'UNSUPPORTED_HUD') throw error;
    const choice = await dialog.showMessageBox(win,{type:'question',buttons:['Отмена','Открыть отдельно'],
      message:'Для оверлеев и восстановления Panorama нужен HUD Manager 0.4.14.',
      detail:'Открыть установленную версию без функций Constellation?',cancelId:0,defaultId:0});
    if (choice.response !== 1) return;
  }
}await startExecutable(a.launchPath)}}
async function startExecutable(executable) {
  const child = spawn(executable, [], {cwd:path.dirname(executable), detached:true, stdio:'ignore'});
  await new Promise((resolve, reject) => {
    const timer = setTimeout(resolve, 2000);
    child.once('error', error => { clearTimeout(timer); reject(error); });
    child.once('exit', (code, signal) => {
      clearTimeout(timer);
      if (code === 0) resolve();
      else reject(Error('Приложение завершилось при запуске (' + (signal || code) + '). Файл: ' + executable));
    });
  });
  child.unref();
}
if (!app.requestSingleInstanceLock()) {
  app.quit();
} else {
  app.on('second-instance', () => {
    if (win && !win.isDestroyed()) { win.show(); win.focus(); }
  });
  app.whenReady().then(async () => {
    require('./launcher-update').registerLauncherUpdate(() => win);
    workspaces = require('./workspaces').registerWorkspaces(app.getPath('userData'), async tool => {
      let entry = db.find(item => item.id === tool);
      if (!entry) {
        entry = { ...seeds.find(item => item.id === tool) };
        db.push(entry);
        await save();
      }
      if (!entry.installed && tool === 'HUD') {
        const existing = await findExecutable(entry);
        if (existing) { entry.launchPath = existing; entry.installed = 'обнаружен'; await save(); }
      }
      if (!entry.installed) await install(entry);
      if (entry.installed) await launch(entry, true);
    });
    hudSession = require('./hud-session').createHudSession(app.getPath('userData'), workspaces.spectator, () => {
      if (closeAfterHud && win && !win.isDestroyed()) setImmediate(() => win.close());
    }, () => { closeAfterHud = false; });
    // Keep OBS connected when the operator closes a manager and leaves the launcher open.
    workspaces.start().catch(error => console.error('GSI:', error.message));
    try {
      db = JSON.parse(await fs.readFile(file(), 'utf8'));
    } catch (error) {
      if (error.code !== 'ENOENT') throw error;
      db = seeds;
      for (const name of ['GitHub Launcher', 'github-launcher']) {
        const previous = path.join(app.getPath('appData'), name, 'library.json');
        try { db = JSON.parse(await fs.readFile(previous, 'utf8')); break; }
        catch (readError) { if (readError.code !== 'ENOENT') throw readError; }
      }
      await save();
    }
    // Recover installed managers whose library cards were removed in older versions.
    for (const seed of seeds) {
      if (db.some(item => item.id === seed.id)) continue;
      const launchPath = await findExecutable(seed);
      db.push(launchPath ? {...seed, launchPath, installed:'обнаружен'} : {...seed});
      await save();
    }
    win=new BrowserWindow({width:1250,height:850,minWidth:800,minHeight:600,backgroundColor:'#111323',webPreferences:{preload:path.join(__dirname,'preload.js'),contextIsolation:true,nodeIntegration:false,sandbox:true}});win.loadFile(path.join(__dirname,'index.html'));win.webContents.setWindowOpenHandler(()=>({action:'deny'}));win.webContents.on('will-navigate',e=>e.preventDefault());
    win.removeMenu();
    win.on('close', event => {
      if (hudSession.active()) {
        event.preventDefault();
        closeAfterHud = true;
        hudSession.requestClose();
      }
    });
    win.on('closed', () => app.quit());
  }).catch(error => { dialog.showErrorBox('Esports Tools Constellation', error.message); app.quit(); });
}
ipcMain.handle('workspace', (event, tool, game) => {
  if (event.sender !== win.webContents) throw Error('Недоступно');
  return workspaces.openManager(tool, game);
});
app.on('window-all-closed',()=>app.quit());
ipcMain.handle('list',()=>db);ipcMain.handle('refresh',async(_,id)=>refresh(get(id)));ipcMain.handle('install',async(_,id)=>install(get(id)));ipcMain.handle('launch',async(_,id)=>launch(get(id)));ipcMain.handle('add',async(_,x)=>{const u=new URL(x.url);if(u.origin!=='https://github.com'||!/^\/[\w.-]+\/[\w.-]+\/?$/.test(u.pathname))throw Error('Нужна ссылка https://github.com/owner/repo');if(!['exe','zip','python','node'].includes(x.type))throw Error('Неверный тип');const repo=u.pathname.replace(/^\/|\/$/g,'');const a={id:require('node:crypto').randomUUID(),repo,name:String(x.name||repo.split('/')[1]),type:x.type,prefix:String(x.prefix||''),asset:String(x.asset||''),entry:String(x.entry||'')};await refresh(a);db.push(a);await save();return a});ipcMain.handle('remove',async(_,id)=>{if(busy.has(id))throw Error('Идёт установка');db=db.filter(a=>a.id!==id);await save()});ipcMain.handle('openRepo',(_,id)=>shell.openExternal('https://github.com/'+get(id).repo));

ipcMain.handle('uninstall', async (event, id) => {
  if (event.sender !== win.webContents || busy.has(id)) throw Error('Операция недоступна');
  const entry = get(id);
  if (!entry.installed) return;
  busy.add(id);
  try {
    if (id === 'HUD') {
      const closed = await hudSession.closeForUninstall(async () => {
        const answer = await dialog.showMessageBox(win, {
          type:'warning', buttons:['Отмена','Завершить HUD Manager'], defaultId:0, cancelId:0,
          message:'Запущенный лаунчером процесс HUD Manager не завершился.',
          detail:'Завершить этот процесс и продолжить удаление? Несохранённые изменения могут быть потеряны.'
        });
        return answer.response === 1;
      });
      if (!closed) return;
    }
    if (entry.type === 'exe') {
      await require('./manager-install').uninstallManager(id);
    } else {
      const dir = path.resolve(root(), id);
      if (path.dirname(dir) !== root()) throw Error('Некорректная папка приложения');
      await fs.rm(dir, {recursive:true, force:true});
    }
    delete entry.installed;
    delete entry.launchPath;
    delete entry.cwd;
    await save();
  } finally { busy.delete(id); }
});
