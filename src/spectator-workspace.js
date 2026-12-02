'use strict';

const path = require('node:path');
const { app, BrowserWindow, globalShortcut, screen } = require('electron');
const { createSpectator } = require('./spectator');
const graphics = require('./deadlock-graphics');

function spectatorWorkspace(service, reloadOverlays) {
  let baseWindow = null;
  let brandingWindow = null;
  let nativeURL = '';
  let requestedBase = false;
  let refreshSequence = 0;
  let revision = 0;
  let displayError = '';

  function lock(window) {
    window.removeMenu();
    window.webContents.setWindowOpenHandler(() => ({ action: 'deny' }));
    window.webContents.on('will-navigate', event => event.preventDefault());
  }

  function closeBase() {
    ++revision;
    nativeURL = '';
    displayError = '';
    if (baseWindow && !baseWindow.isDestroyed()) baseWindow.destroy();
    baseWindow = null;
  }

  async function loadBase(hud, bounds) {
    const current = ++revision;
    const live = await service();
    if (current !== revision || !controls.status().enabled) return;
    if (!baseWindow || baseWindow.isDestroyed()) {
      baseWindow = new BrowserWindow({
        ...bounds, show:false, transparent:true, backgroundColor:'#00000000',
        hasShadow:false, frame:false, focusable:false, skipTaskbar:true, enableLargerThanScreen:true,
        webPreferences:{sandbox:true, contextIsolation:true, nodeIntegration:false, backgroundThrottling:false},
      });
      lock(baseWindow);
      baseWindow.setIgnoreMouseEvents(true);
      baseWindow.setAlwaysOnTop(true, 'floating');
    }
    const window = baseWindow;
    try {
      await window.loadFile(path.join(__dirname, 'spectator-view/index.html'), {
        query:{hud, service:live.baseURL, reload:String(current)},
      });
    } catch (error) {
      if (current !== revision) return;
      throw error;
    }
    if (current === revision && !window.isDestroyed()) {
      nativeURL = hud;
      displayError = '';
      window.showInactive();
      controls.raise();
    }
  }

  const controls = createSpectator({
    BrowserWindow, globalShortcut, screen, resolveGraphic:graphics.resolveGraphic, reloadOverlays,
    refreshHUD: async () => {
      refreshSequence++;
      if (requestedBase) await loadBase(await graphics.resolveBaseHUD(), controls.selectedDisplay().bounds);
      else if (baseWindow && !baseWindow.isDestroyed()) baseWindow.webContents.reloadIgnoringCache();
    },
    onChange(status) {
      if (!status.enabled) closeBase();
      else if (baseWindow && !baseWindow.isDestroyed()) baseWindow.setBounds(controls.selectedDisplay().bounds);
    },
  });
  const status = () => {
    const current = controls.status();
    return {...current, refreshSequence, base:Boolean(nativeURL), error:[current.error,displayError].filter(Boolean).join('\n')};
  };
  async function command(action, value) {
    switch (action) {
      case 'enable':
        if (controls.enable(value).enabled && (!baseWindow || baseWindow.isDestroyed())) {
          const bounds = controls.selectedDisplay().bounds;
          await loadBase('', bounds);
          if (requestedBase) {
            try { await loadBase(await graphics.resolveBaseHUD(), bounds); }
            catch { displayError = 'Основной HUD ожидает Deadlock HUD Manager. После его запуска нажмите Alt+R.'; }
          }
        }
        break;
      case 'disable': controls.disable(); break;
      case 'monitor': controls.setDisplay(value); break;
      case 'toggle': await controls.toggle(value); break;
      case 'refresh': await controls.refresh(); break;
      case 'base':
        if (!controls.status().enabled) throw Error('Включите режим наблюдателя');
        requestedBase = value === true;
        try {
          const hud = requestedBase ? await graphics.resolveBaseHUD() : '';
          await loadBase(hud, controls.selectedDisplay().bounds);
        } catch (error) { displayError = error.message; }
        break;
      case 'status': break;
      default: throw Error('Неизвестная команда');
    }
    return status();
  }
  async function branding() {
    if (brandingWindow && !brandingWindow.isDestroyed()) {
      brandingWindow.show(); brandingWindow.focus(); return;
    }
    brandingWindow = new BrowserWindow({
      width:950, height:730, title:'Deadlock HUD Manager · Команды',
      webPreferences:{preload:path.join(__dirname,'studio-preload.js'),sandbox:true,contextIsolation:true,nodeIntegration:false},
    });
    lock(brandingWindow);
    await brandingWindow.loadFile(path.join(__dirname,'studio','branding.html'), {query:{game:'deadlock'}});
  }
  app.once('before-quit', () => controls.dispose());
  return {command, branding};
}
module.exports = { spectatorWorkspace };
