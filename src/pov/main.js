'use strict';

const fs = require('node:fs/promises');
const path = require('node:path');
const { fileURLToPath } = require('node:url');
const { emptySettings, settings, vmixUrl } = require('./model');

async function requestVmix(url) {
  let response;
  try {
    response = await fetch(url, { signal: AbortSignal.timeout(4500), redirect: 'error' });
    if (response.ok) return await response.text();
  } catch {
    throw new Error('Нет ответа от vMix. Проверьте адрес и включите Web Controller в настройках vMix.');
  }
  throw new Error('vMix отклонил запрос (HTTP ' + response.status + '). Проверьте вход и Web Controller.');
}

function registerPov(ipcMain, dataDir) {
  const file = path.join(dataDir, 'pov-settings.json');
  function handle(channel, fn) {
    ipcMain.handle('pov:' + channel, (event, ...args) => {
      const page = new URL(event.senderFrame.url);
      if (page.protocol !== 'file:' || fileURLToPath(page) !== path.join(__dirname, 'index.html')) {
        throw new Error('Команда доступна только в POV Manager.');
      }
      return fn(...args);
    });
  }

  handle('load', async () => {
    try {
      return settings(JSON.parse(await fs.readFile(file, 'utf8')));
    } catch (error) {
      if (error.code === 'ENOENT') return emptySettings();
      throw error;
    }
  });
  let pending = Promise.resolve();
  handle('save', value => {
    const next = settings(value);
    const write = pending.then(async () => {
      await fs.mkdir(dataDir, { recursive: true });
      await fs.writeFile(file + '.tmp', JSON.stringify(next, null, 2), 'utf8');
      await fs.rename(file + '.tmp', file);
      return next;
    });
    pending = write.catch(() => {});
    return write;
  });
  handle('inputs', endpoint => requestVmix(vmixUrl(endpoint)));
  handle('switch', async (endpoint, action, source, destination) => {
    if (typeof action !== 'string') throw new Error('Укажите действие.');
    await requestVmix(vmixUrl(endpoint, action, source, destination));
  });
}

module.exports = { registerPov };
