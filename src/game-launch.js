'use strict';

const fs = require('node:fs/promises');
const path = require('node:path');
const { execFile, spawn } = require('node:child_process');
const { promisify } = require('node:util');
const exec = promisify(execFile);

function launchArgs(game) {
  switch (game) {
    case 'cs2': return ['-applaunch', '730', '+exec', 'constellation_hide'];
    case 'dota2': return ['-applaunch', '570', '-gamestateintegration', '+exec', 'constellation_hide'];
    default: throw Error('Неизвестная дисциплина');
  }
}

async function steamExecutable() {
  const candidates = [];
  try {
    const reg = path.join(process.env.SystemRoot, 'System32', 'reg.exe');
    const { stdout } = await exec(reg, ['query', 'HKCU\\Software\\Valve\\Steam', '/v', 'SteamExe'], { windowsHide: true });
    const match = stdout.match(/^\s*SteamExe\s+REG_SZ\s+(.+)$/im);
    if (match) candidates.push(path.normalize(match[1].trim()));
  } catch { /* Standard locations also work without a per-user registry entry. */ }
  for (const root of [process.env['ProgramFiles(x86)'], process.env.ProgramFiles]) {
    if (root) candidates.push(path.join(root, 'Steam', 'steam.exe'));
  }
  for (const candidate of candidates) {
    if (path.basename(candidate).toLowerCase() === 'steam.exe' && path.isAbsolute(candidate) &&
        (await fs.stat(candidate).catch(() => null))?.isFile()) return candidate;
  }
  throw Error('Не найден Steam. Запустите клиент Steam на этом компьютере и повторите.');
}

async function launchGame(game) {
  const args = launchArgs(game);
  const executable = await steamExecutable();
  await new Promise((resolve, reject) => {
    const child = spawn(executable, args, { cwd: path.dirname(executable), detached: true, stdio: 'ignore' });
    child.once('error', reject);
    child.once('spawn', () => { child.unref(); resolve(); });
  });
}
module.exports = { launchArgs, launchGame };
