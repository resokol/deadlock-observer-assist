'use strict';

const fs = require('node:fs/promises');
const { COPYFILE_EXCL } = require('node:fs').constants;
const path = require('node:path');
const { createHash, randomUUID } = require('node:crypto');

const prefix = '// Esports Tools Constellation ';
const checksum = text => createHash('sha256').update(text).digest('hex');
const managed = body => prefix + checksum(body) + '\n' + body;

function isUnmodified(text) {
  const end = text.indexOf('\n');
  return end !== -1 && text.slice(0, end) === prefix + checksum(text.slice(end + 1));
}

async function directory(parent, name, create = false) {
  const dir = path.join(parent, name);
  if (create) {
    try { await fs.mkdir(dir); }
    catch (error) { if (error.code !== 'EEXIST') throw error; }
  }
  const stat = await fs.lstat(dir).catch(error => {
    if (error.code === 'ENOENT') throw Error('Выберите корневую папку установленной игры. Отсутствует ' + dir);
    throw error;
  });
  if (!stat.isDirectory()) throw Error('Требуется обычная папка: ' + dir);
  return dir;
}

async function existing(file) {
  const stat = await fs.lstat(file).catch(error => {
    if (error.code === 'ENOENT') return null;
    throw error;
  });
  if (!stat) return null;
  if (!stat.isFile() || stat.size > 128 * 1024) throw Error('Конфликт существующего файла: ' + file);
  const text = await fs.readFile(file, 'utf8');
  if (!isUnmodified(text)) throw Error('Сохраните и переименуйте существующий файл перед установкой: ' + file);
  return text;
}

async function installGameConfig(game, root, gsi) {
  if (game === 'dota') game = 'dota2';
  if (!['cs2', 'dota2'].includes(game)) throw Error('Неизвестная дисциплина');
  if (typeof gsi !== 'string' || !gsi.trim()) throw Error('Пустая конфигурация GSI');
  const base = await fs.realpath(root);
  const gameDir = await directory(base, 'game');
  const content = await directory(gameDir, game === 'cs2' ? 'csgo' : 'dota');
  const cfgDir = await directory(content, 'cfg');
  const gsiDir = game === 'cs2' ? cfgDir : await directory(cfgDir, 'gamestate_integration', true);
  const entries = [
    [path.join(cfgDir, 'constellation_hide.cfg'), game === 'cs2' ? 'cl_draw_only_deathnotices 1\n' : 'hud_toggle_visibility\n'],
    [path.join(cfgDir, 'constellation_restore.cfg'), game === 'cs2' ? 'cl_draw_only_deathnotices 0\n' : 'hud_toggle_visibility\n'],
    [path.join(gsiDir, 'gamestate_integration_constellation.cfg'), gsi],
  ];
  // Check all conflicts first. Publish the game listener last, after both HUD controls exist.
  const before = await Promise.all(entries.map(([file]) => existing(file)));
  for (const [index, [file, body]] of entries.entries()) {
    const next = managed(body);
    if (before[index] === next) continue;
    const temp = file + '.' + randomUUID() + '.tmp';
    try {
      await fs.writeFile(temp, next, { flag: 'wx', mode: 0o600 });
      if (before[index] === null) {
        try {
          await fs.link(temp, file);
        } catch (error) {
          // Steam libraries on exFAT do not support hard links.
          if (['ENOTSUP', 'EOPNOTSUPP', 'EPERM', 'ENOSYS'].includes(error.code)) {
            await fs.copyFile(temp, file, COPYFILE_EXCL);
          } else if (error.code !== 'EEXIST' || await existing(file) !== next) {
            throw error;
          }
        }
      } else {
        if (await existing(file) !== before[index]) throw Error('Файл изменился во время установки: ' + file);
        await fs.rename(temp, file);
      }
    } finally { await fs.rm(temp, { force: true }); }
  }
  return { cfgDir, files: entries.map(([file]) => file), hideCommand: 'exec constellation_hide', restoreCommand: 'exec constellation_restore' };
}

module.exports = { installGameConfig };
