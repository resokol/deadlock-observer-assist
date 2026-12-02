'use strict';

const KEYS = ['Alt+1', 'Alt+2', 'Alt+3', 'Alt+4', 'Alt+R'];

function createSpectator({ BrowserWindow, globalShortcut, screen, resolveGraphic,
  refreshHUD, reloadOverlays, onChange = () => {} }) {
  const owned = new Set();
  let enabled = false;
  let disposed = false;
  let displayId = 'primary';
  let activeSlot = null;
  let targetSlot = null;
  let generation = 0;
  let error = null;
  let win = null;

  function status() {
    return {
      enabled, displayId, activeSlot, error,
      displays: screen.getAllDisplays().map((d, index) => ({
        id: String(d.id), label: d.label || 'Экран ' + (index + 1),
      })),
    };
  }
  function notify() {
    const current = status();
    onChange(current);
    return current;
  }
  function selectedDisplay() {
    return screen.getAllDisplays().find(d => String(d.id) === displayId) || screen.getPrimaryDisplay();
  }
  function dropWindow() {
    const old = win;
    win = null;
    activeSlot = null;
    if (old && !old.isDestroyed()) old.destroy();
  }
  function fail(message) {
    error = message;
    return notify();
  }
  function updateScreens() {
    if (displayId !== 'primary' && !screen.getAllDisplays().some(d => String(d.id) === displayId)) displayId = 'primary';
    if (win && !win.isDestroyed()) win.setBounds(selectedDisplay().bounds);
    return notify();
  }
  function setDisplay(id) {
    if (id !== 'primary' && !screen.getAllDisplays().some(d => String(d.id) === String(id))) {
      return fail('Выбранный экран недоступен');
    }
    displayId = String(id);
    error = null;
    return updateScreens();
  }
  async function toggle(slot) {
    if (!enabled) return fail('Включите режим наблюдателя');
    if (!Number.isInteger(slot) || slot < 1 || slot > 4) return fail('Неизвестная графика');
    const ticket = ++generation;
    const hide = targetSlot === slot;
    targetSlot = hide ? null : slot;
    dropWindow();
    error = null;
    if (hide) return notify();
    try {
      const url = new URL(await resolveGraphic(slot - 1));
      if (ticket !== generation) return status();
      if (url.protocol !== 'http:' || url.hostname !== '127.0.0.1' || url.username || url.password) {
        throw Error('Некорректный адрес локальной графики');
      }
      const next = new BrowserWindow({
        ...selectedDisplay().bounds, transparent: true, backgroundColor: '#00000000',
        frame: false, roundedCorners: false, focusable: false, skipTaskbar: true,
        hasShadow: false, show: false, fullscreenable: false, enableLargerThanScreen: true,
        webPreferences: { sandbox: true, contextIsolation: true, nodeIntegration: false,
          backgroundThrottling: false, partition: 'spectator-graphics' },
      });
      win = next;
      next.removeMenu();
      next.webContents.setWindowOpenHandler(() => ({ action: 'deny' }));
      next.webContents.on('will-navigate', event => event.preventDefault());
      next.webContents.on('will-redirect', event => event.preventDefault());
      next.webContents.on('render-process-gone', () => {
        if (next !== win) return;
        ++generation;
        targetSlot = null;
        dropWindow();
        fail('Окно графики остановлено. Откройте его повторно.');
      });
      next.once('closed', () => {
        if (next !== win) return;
        ++generation;
        win = null;
        activeSlot = targetSlot = null;
        notify();
      });
      next.setIgnoreMouseEvents(true);
      next.setAlwaysOnTop(true, 'screen-saver', 1);
      await next.loadURL(url.href);
      if (ticket !== generation) return status();
      next.showInactive();
      next.moveTop();
      activeSlot = slot;
      return notify();
    } catch (cause) {
      if (ticket !== generation) return status();
      targetSlot = null;
      dropWindow();
      // Chromium navigation errors can include the private broadcast URL.
      const detail = cause?.code?.startsWith?.('ERR_') ? cause.code : cause?.message;
      return fail(String(detail || 'Не удалось открыть графику').replace(/https?:\/\/\S+/gi, '[локальный адрес]'));
    }
  }

  async function refresh() {
    if (!enabled) return fail('Включите режим наблюдателя');
    const current = generation;
    error = null;
    const tasks = [];
    if (win && activeSlot) tasks.push(() => win.webContents.reloadIgnoringCache());
    if (refreshHUD) tasks.push(refreshHUD);
    if (reloadOverlays) tasks.push(reloadOverlays);
    const results = await Promise.allSettled(tasks.map(task => Promise.resolve().then(task)));
    if (current !== generation || !enabled) return status();
    const failed = results.filter(r => r.status === 'rejected').length;
    if (failed) return fail('Не удалось обновить источники: ' + failed);
    return notify();
  }
  function releaseKeys() {
    for (const key of owned) globalShortcut.unregister(key);
    owned.clear();
  }
  function enable(id) {
    if (disposed) return fail('Режим наблюдателя завершён');
    if (id !== undefined) {
      const selected = setDisplay(id);
      if (selected.error) return selected;
    }
    if (enabled) return status();
    for (const [index, key] of KEYS.entries()) {
      try {
        if (!globalShortcut.register(key, index === 4 ? refresh : () => toggle(index + 1))) throw Error();
        owned.add(key);
      } catch {
        releaseKeys();
        return fail('Не удалось зарегистрировать ' + key + '. Проверьте сочетание в других программах.');
      }
    }
    enabled = true;
    error = null;
    return notify();
  }
  function disable() {
    enabled = false;
    ++generation;
    targetSlot = null;
    releaseKeys();
    dropWindow();
    error = null;
    return notify();
  }

  const events = ['display-added', 'display-removed', 'display-metrics-changed'];
  for (const event of events) screen.on(event, updateScreens);
  return {
    status, selectedDisplay, setDisplay, enable, disable, toggle, refresh,
    dispose() {
      if (disposed) return;
      disposed = true;
      for (const event of events) screen.removeListener(event, updateScreens);
      disable();
    },
  };
}

module.exports = { createSpectator };
