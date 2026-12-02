'use strict';

const path = require('node:path');
const fs = require('node:fs/promises');
const { launchGame } = require('./game-launch');
const { randomUUID } = require('node:crypto');
const { fileURLToPath } = require('node:url');
const { app, BrowserWindow, clipboard, dialog, ipcMain, screen } = require('electron');
const { startService } = require('./live');
const { installGameConfig } = require('./game-config');
const { registerPov } = require('./pov/main');

function registerWorkspaces(dataDir, openDeadlock) {
  const managers = new Map();
  const overlays = new Map();
  const studioFile = path.join(__dirname, 'studio', 'index.html');
  let servicePromise;

  function service() {
    if (!servicePromise) {
      servicePromise = startService(dataDir).catch(error => {
        servicePromise = undefined;
        throw error;
      });
    }
    return servicePromise;
  }

  function validateGame(game) {
    if (!['cs2', 'dota2'].includes(game)) throw Error('Неизвестная дисциплина');
  }

  function watchWindow(window, registry, key) {
    registry.set(key, window);
    window.once('closed', () => registry.delete(key));
    window.webContents.setWindowOpenHandler(() => ({ action: 'deny' }));
    window.webContents.on('will-navigate', event => event.preventDefault());
    window.removeMenu();
  }

  async function openManager(tool, game) {
    if (!['HUD', 'Stat', 'POV'].includes(tool)) throw Error('Неизвестный менеджер');
    if (game === 'deadlock' && tool === 'HUD') return openDeadlock(tool);
    if (tool !== 'POV' || game !== 'universal') validateGame(game);
    const live = await service();
    const isPov = tool === 'POV';
    const key = isPov ? 'POV' : tool + '/' + game;
    const existing = managers.get(key);
    if (existing) {
      if (existing.isMinimized()) existing.restore();
      existing.focus();
      return;
    }
    const window = new BrowserWindow({
      width: 1250, height: 850, minWidth: 820, minHeight: 580,
      backgroundColor: '#171a20', title: tool + ' Manager · Esports Tools Constellation',
      webPreferences: {
        preload: path.join(__dirname, isPov ? 'pov/preload.js' : 'studio-preload.js'),
        sandbox: true, contextIsolation: true, nodeIntegration: false,
      },
    });
    watchWindow(window, managers, key);
    try {
      if (isPov) {
        await window.loadFile(path.join(__dirname, 'pov/index.html'), {
          query: { base: live.baseURL, game: game === 'universal' ? 'manual' : game },
        });
      } else {
        await window.loadFile(studioFile, { query: { tool, game } });
      }
    } catch (error) {
      window.destroy();
      throw error;
    }
  }

  function studioHandle(channel, handler) {
    ipcMain.handle('studio:' + channel, async (event, game, ...args) => {
      validateGame(game);
      const frame = event.senderFrame;
      if (!frame || frame !== event.sender.mainFrame) throw Error('Недоступно');
      const url = new URL(frame.url);
      if (url.protocol !== 'file:' || fileURLToPath(url) !== studioFile ||
          url.searchParams.get('game') !== game) throw Error('Недоступно');
      return handler(await service(), game, BrowserWindow.fromWebContents(event.sender), ...args);
    });
  }

  const overlayURL = (live, game) => live.baseURL + '/studio/overlay.html?game=' + game;
  studioHandle('info', live => ({ baseURL: live.baseURL }));
  studioHandle('discipline', async (live, game, window, target) => {
    const tool = new URL(window.webContents.getURL()).searchParams.get('tool');
    if (!['HUD', 'Stat'].includes(tool)) throw Error('Неизвестный менеджер');
    if (target === 'deadlock') return openDeadlock(tool);
    validateGame(target);
    return openManager(tool, target);
  });
  studioHandle('copyURL', (live, game) => clipboard.writeText(overlayURL(live, game)));
  studioHandle('layout', (live, game) => live.getLayout(game));
  studioHandle('saveLayout', (live, game, window, layout) => live.setLayout(game, layout));
  async function configure(live, game, window, reuse) {
    const savedPath = path.join(dataDir, 'game-root-' + game + '.txt');
    let root;
    if (reuse) {
      try { root = await fs.readFile(savedPath, 'utf8'); }
      catch (error) { if (error.code !== 'ENOENT') throw error; }
      if (root && !(await fs.stat(root).catch(() => null))?.isDirectory()) root = null;
    }
    if (!root) {
      const picked = await dialog.showOpenDialog(window, {
        title: 'Выберите папку ' + (game === 'cs2' ? 'Counter-Strike Global Offensive' : 'dota 2 beta'),
        properties: ['openDirectory'],
      });
      if (picked.canceled) return { canceled: true, message: 'Выбор папки отменён' };
      root = picked.filePaths[0];
    }
    const installed = await installGameConfig(game, root, live.config(game));
    const temp = savedPath + '.' + randomUUID();
    try {
      await fs.writeFile(temp, root);
      await fs.rename(temp, savedPath);
    } finally { await fs.rm(temp, { force: true }); }
    return { canceled: false, message: 'Конфигурация установлена: ' + installed.cfgDir };
  }
  studioHandle('install', (live, game, window) => configure(live, game, window, false));
  studioHandle('launchGame', async (live, game, window) => {
    const setup = await configure(live, game, window, true);
    if (setup.canceled) return setup;
    await launchGame(game);
    return { canceled: false, message: 'Запрос на запуск передан Steam. Если игра уже была открыта, полностью закройте её и повторите запуск.' };
  });
  studioHandle('overlay', async (live, game, parent) => {
    const existing = overlays.get(game);
    if (existing) {
      existing.close();
      return;
    }
    const display = screen.getDisplayMatching(parent.getBounds());
    const overlay = new BrowserWindow({
      ...display.bounds, transparent: true, frame: false, focusable: false,
      skipTaskbar: true, show: false, hasShadow: false,
      webPreferences: { sandbox: true, contextIsolation: true, nodeIntegration: false },
    });
    watchWindow(overlay, overlays, game);
    const closeOverlay = () => { if (!overlay.isDestroyed()) overlay.close(); };
    parent.once('closed', closeOverlay);
    overlay.once('closed', () => parent.removeListener('closed', closeOverlay));
    overlay.setIgnoreMouseEvents(true);
    overlay.setAlwaysOnTop(true, 'screen-saver');
    try {
      await overlay.loadURL(overlayURL(live, game));
      overlay.showInactive();
    } catch (error) {
      overlay.destroy();
      throw error;
    }
  });

  require('./branding').registerBranding(ipcMain, dataDir, service);
  const spectator = require('./spectator-workspace').spectatorWorkspace(service, () => {
    for (const window of overlays.values()) if (!window.isDestroyed()) window.webContents.reloadIgnoringCache();
  });
  registerPov(ipcMain, dataDir);
  let closing = false;
  let flushed = false;
  app.on('before-quit', event => {
    if (!servicePromise || flushed) return;
    event.preventDefault();
    if (closing) return;
    closing = true;
    servicePromise.then(live => live.close()).catch(error => console.error(error.message)).finally(() => {
      flushed = true;
      app.quit();
    });
  });
  return { openManager, start: service, spectator };
}

module.exports = { registerWorkspaces };
