'use strict';

const fs = require('node:fs/promises');
const path = require('node:path');
const {downloadFile, runInstaller} = require('./transfer');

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

async function downloadLauncher(version, folder, request, report) {
  if (!versionPattern.test(version)) throw Error('Некорректный номер версии');
  const filename = 'Esports-Tools-Constellation-Setup-' + version + '.exe';
  const base = new URL(version + '/', channel);
  report({stage:'metadata'});
  const sums = await request(new URL('SHA256SUMS-Constellation-' + version + '.txt', base).href,
    {credentials:'omit', cache:'no-store', signal:AbortSignal.timeout(15000)});
  if (!sums.ok) throw Error('Список контрольных сумм: HTTP ' + sums.status);
  const entries = (await sums.text()).split(/\r?\n/).map(line => /^([0-9a-f]{64})\s+\*?(.+)$/i.exec(line));
  const matches = entries.filter(match => match && match[2] === filename);
  if (matches.length !== 1) throw Error('Не найдена однозначная контрольная сумма SHA-256 для ' + filename);
  await fs.mkdir(folder, {recursive:true});
  const dest = path.join(folder, filename);
  await downloadFile(new URL(filename, base).href, dest, {request, report, sha256:matches[0][1]});
  return dest;
}

function registerLauncherUpdate(getWindow) {
  const {app, ipcMain, BrowserWindow, session, shell, dialog} = require('electron');
  const account = session.fromPartition('persist:constellation-github-updates');
  let signIn;
  let latest;
  let installing = false;
  const folder = path.join(app.getPath('userData'), 'launcher-updates');
  const marker = path.join(folder, 'pending-version.txt');
  ipcMain.handle('launcher-update', async (event, action) => {
    const owner = getWindow();
    if (!owner || event.sender !== owner.webContents || event.senderFrame !== event.sender.mainFrame) throw Error('Недоступно');
    const current = app.getVersion();
    if (action === 'version') return current;
    if (action === 'installed-update') {
      let target;
      try { target = await fs.readFile(marker, 'utf8'); }
      catch (error) { if (error.code === 'ENOENT') return null; throw error; }
      if (!versionPattern.test(target) || compareVersions(current, target) < 0) return null;
      await fs.rm(marker, {force:true});
      await fs.rm(path.join(folder, 'Esports-Tools-Constellation-Setup-' + target + '.exe'), {force:true}).catch(() => {});
      return current;
    }
    if (action === 'check') {
      latest = null;
      const result = await check(current, account.fetch.bind(account));
      if (result.state === 'available') latest = result.latest;
      return result;
    }
    if (action === 'download' && latest) {
      if (installing) throw Error('Обновление уже выполняется');
      const target = latest;
      installing = true;
      const report = state => {
        if (!owner.isDestroyed()) owner.webContents.send('progress', {id:'launcher', title:'Constellation ' + target, ...state});
      };
      try {
        const answer = await dialog.showMessageBox(owner, {type:'question', defaultId:0, cancelId:0,
          buttons:['Отмена','Скачать и установить'], message:'Обновить Constellation до ' + target + '?',
          detail:'Лаунчер проверит SHA-256 и откроет установщик Windows.'});
        if (answer.response !== 1) return;
        const exe = await downloadLauncher(target, folder, account.fetch.bind(account), report);
        await fs.writeFile(marker, target, 'utf8');
        try { await runInstaller(exe, [], report); }
        catch (error) { await fs.rm(marker, {force:true}); throw error; }
        report({stage:'restart'});
      } catch (error) {
        report({stage:'failed', detail:error.message});
        throw error;
      } finally { installing = false; }
      return;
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
module.exports = {compareVersions, check, downloadLauncher, registerLauncherUpdate};
