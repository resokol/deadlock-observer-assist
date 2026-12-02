'use strict';

const repo = 'https://github.com/resokol/deadlock-observer-assist';
const channel = 'https://raw.githubusercontent.com/resokol/deadlock-observer-assist/refs/heads/constellation-downloads/latest.json';
const versionPattern = /^(0|[1-9]\d{0,5})\.(0|[1-9]\d{0,5})\.(0|[1-9]\d{0,5})$/;

function compareVersions(a, b) {
  if (!versionPattern.test(a) || !versionPattern.test(b)) throw Error('Некорректный номер версии');
  const right = b.split('.').map(Number);
  return a.split('.').map(Number).reduce((diff, n, index) => diff || n - right[index], 0);
}

async function check(current, request) {
  const url = new URL(channel);
  url.searchParams.set('check', require('node:crypto').randomUUID());
  const response = await request(url.href, {credentials:'omit', cache:'no-store', signal:AbortSignal.timeout(15000)});
  if (!response.ok) throw Error('Канал обновлений: HTTP ' + response.status);
  const {version} = await response.json();
  if (typeof version !== 'string') throw Error('Отсутствует версия в канале обновлений');
  const diff = compareVersions(version, current);
  return {current, latest:version, state:diff > 0 ? 'available' : diff === 0 ? 'current' : 'ahead'};
}

function registerLauncherUpdate(getWindow) {
  const {app, ipcMain, BrowserWindow, session, shell} = require('electron');
  const account = session.fromPartition('persist:constellation-github-updates');
  let signIn;
  let latest;
  ipcMain.handle('launcher-update', async (event, action) => {
    const owner = getWindow();
    if (!owner || event.sender !== owner.webContents || event.senderFrame !== event.sender.mainFrame) throw Error('Недоступно');
    const current = app.getVersion();
    if (action === 'version') return current;
    if (action === 'check') {
      latest = null;
      const result = await check(current, account.fetch.bind(account));
      if (result.state === 'available') latest = result.latest;
      return result;
    }
    if (action === 'download' && latest) {
      return shell.openExternal(repo + '/blob/constellation-downloads/' + latest +
        '/Esports-Tools-Constellation-Setup-' + latest + '.exe?raw=true');
    }
    if (action === 'releases') return shell.openExternal(repo + '/blob/constellation-downloads/LATEST.md');
    if (action !== 'login') throw Error('Сначала проверьте обновления');
    if (signIn && !signIn.isDestroyed()) { signIn.focus(); return; }
    signIn = new BrowserWindow({parent:owner,width:850,height:750,title:'GitHub · Доступ к обновлениям',
      webPreferences:{session:account, sandbox:true, contextIsolation:true, nodeIntegration:false}});
    signIn.removeMenu();
    signIn.webContents.setWindowOpenHandler(()=>({action:'deny'}));
    signIn.webContents.on('will-navigate',(e,url)=>{if(new URL(url).origin!=='https://github.com') e.preventDefault();});
    signIn.on('closed',()=>{signIn=null; if(!owner.isDestroyed()) owner.webContents.send('update-account-closed');});
    await signIn.loadURL('https://github.com/login?return_to='+encodeURIComponent('/resokol/deadlock-observer-assist'));
  });
}
module.exports = {compareVersions, check, registerLauncherUpdate};
