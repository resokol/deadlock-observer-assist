'use strict';

const fs = require('node:fs/promises');
const path = require('node:path');
const { createHash } = require('node:crypto');
const { fileURLToPath } = require('node:url');
const { emptySettings, settings, vmixUrl, localVmix, photoId } = require('./model');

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
  const photoDir = path.join(dataDir, 'pov-photos');
  function photoFile(id) {
    if (typeof id !== 'string' || !photoId.test(id)) throw new Error('Недопустимое фото.');
    return path.join(photoDir, id);
  }
  handle('store-photo', async bytes => {
    if (!(bytes instanceof Uint8Array) || bytes.byteLength > 16 * 1024 * 1024) throw new Error('Слишком большое фото.');
    const png = Buffer.from(bytes);
    if (!png.subarray(0, 8).equals(Buffer.from('89504e470d0a1a0a', 'hex'))) throw new Error('Выберите изображение PNG.');
    const id = createHash('sha256').update(png).digest('hex') + '.png';
    await fs.mkdir(photoDir, {recursive:true});
    await fs.writeFile(photoFile(id), png);
    return id;
  });
  handle('photo-preview', async id => 'data:image/png;base64,' + (await fs.readFile(photoFile(id))).toString('base64'));
  handle('add-photo', async (endpoint, id) => {
    if (!localVmix(endpoint)) throw new Error('Для удалённого vMix укажите готовый вход с фото.');
    const filename = photoFile(id);
    await fs.access(filename);
    const url = vmixUrl(endpoint);
    url.searchParams.set('Function', 'AddInput');
    url.searchParams.set('Value', 'Image|' + filename);
    await requestVmix(url);
  });
  handle('deadlock', async () => {
    const { POV_MATCH_URL } = require('../deadlock-graphics');
    const { normalizeDeadlock } = require('./deadlock');
    const response = await fetch(POV_MATCH_URL, {redirect:'error', signal:AbortSignal.timeout(1500)});
    if (!response.ok) throw new Error('Данные Deadlock временно недоступны.');
    return normalizeDeadlock(await response.json());
  });
  handle('inputs', endpoint => requestVmix(vmixUrl(endpoint)));
  handle('switch', async (endpoint, action, source, destination) => {
    if (typeof action !== 'string') throw new Error('Укажите действие.');
    await requestVmix(vmixUrl(endpoint, action, source, destination));
  });
}

module.exports = { registerPov };
