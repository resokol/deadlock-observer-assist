'use strict';

const path = require('node:path');
const fs = require('node:fs/promises');
const {execFile} = require('node:child_process');
const {promisify} = require('node:util');
const exec = promisify(execFile);

// AppId values shipped in the managers' Inno Setup projects.
const productIds = {
  HUD: 'DB4ECEFE-0BE6-45D3-9A49-FCD9F0400470',
  POV: '552E69B7-7A89-4D50-A103-4C4B1F0ED4D4',
  Stat: '1187B883-F15B-4E2A-B9EC-BA2EB6D503ED',
};

async function managerRegistration(id) {
  if (!Object.hasOwn(productIds, id)) return null;
  const key = '{' + productIds[id] + '}_is1';
  const roots = ['HKCU:', 'HKLM:'].flatMap(hive =>
    ['Software', 'Software\\WOW6432Node'].map(prefix =>
      "'" + [hive, prefix, 'Microsoft', 'Windows', 'CurrentVersion', 'Uninstall', key].join('\\') + "'"));
  const script = "$ErrorActionPreference='Stop'; [Console]::OutputEncoding=[Text.UTF8Encoding]::new($false); " +
    "foreach ($k in @(" + roots.join(',') + ")) { if (Test-Path -LiteralPath $k) {" +
    "Get-ItemProperty -LiteralPath $k | Select-Object InstallLocation,UninstallString | ConvertTo-Json -Compress; break } }";
  const {stdout} = await exec('powershell.exe', ['-NoProfile', '-NonInteractive', '-Command', script],
    {windowsHide:true, timeout:15000});
  return stdout.trim() ? JSON.parse(stdout) : null;
}

function uninstallPath(row) {
  if (!row?.InstallLocation || !path.win32.isAbsolute(row.InstallLocation)) return null;
  const exe = String(row.UninstallString || '').trim().replace(/^"([^"]+)"$/, '$1');
  const dir = path.win32.resolve(row.InstallLocation).toLowerCase();
  if (!/^unins\d{3}\.exe$/i.test(path.win32.basename(exe)) ||
      path.win32.dirname(path.win32.resolve(exe)).toLowerCase() !== dir) return null;
  return exe;
}

async function uninstallManager(id) {
  const row = await managerRegistration(id);
  const exe = uninstallPath(row);
  if (!exe) throw Error('Штатный деинсталлятор не найден. Проверьте раздел «Установленные приложения» Windows.');
  await fs.access(exe);
  await exec(exe, [], {cwd:path.dirname(exe)});
  if (await managerRegistration(id)) throw Error('Удаление отменено или ещё не завершено. Приложение осталось в библиотеке.');
}

module.exports = {managerRegistration, uninstallManager, uninstallPath};
