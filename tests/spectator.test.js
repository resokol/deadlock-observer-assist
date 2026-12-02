'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const { EventEmitter } = require('node:events');
const { createSpectator } = require('../src/spectator');

function setup(opts = {}) {
  const keys = new Map(), windows = [], request = [], changes = [];
  const screen = new EventEmitter();
  const displays = [
    { id: 21, label: 'Operator', bounds: { x: 0, y: 0, width: 1920, height: 1080 } },
    { id: 32, label: 'Spectator', bounds: { x: -2560, y: 0, width: 2560, height: 1440 } },
  ];
  screen.getAllDisplays = () => displays;
  screen.getPrimaryDisplay = () => displays[0];
  class BrowserWindow extends EventEmitter {
    constructor(options) {
      super(); this.options = options; this.webContents = new EventEmitter();
      this.webContents.setWindowOpenHandler = fn => { this.openHandler = fn; };
      this.webContents.reloadIgnoringCache = () => { this.reloaded = true; };
      windows.push(this);
    }
    removeMenu() {}
    setAlwaysOnTop(...args) { this.topmost = args; }
    setIgnoreMouseEvents(value) { this.clickThrough = value; }
    isDestroyed() { return Boolean(this.destroyed); }
    destroy() { this.destroyed = true; this.emit('closed'); }
    loadURL(url) { this.url = url; return Promise.resolve(); }
    showInactive() { this.shown = true; }
    moveTop() { this.raised = true; }
    setBounds(bounds) { this.bounds = bounds; }
  }
  const controller = createSpectator({ screen, BrowserWindow,
    globalShortcut: {
      register(key, fn) { if (keys.has(key)) return false; keys.set(key, fn); return true; },
      unregister(key) { keys.delete(key); },
    },
    resolveGraphic(i) { request.push(i); return 'http://127.0.0.1:53557/graphics/' + i; },
    onChange: s => changes.push(s), ...opts,
  });
  return { controller, screen, displays, keys, windows, request, changes };
}

test('global shortcuts require opt-in and roll back only owned keys on conflict', () => {
  const { controller, keys, screen } = setup();
  assert.equal(keys.size, 0);
  assert.equal(controller.status().enabled, false);
  keys.set('Alt+2', 'other');
  const collision = controller.enable();
  assert.equal(collision.enabled, false);
  assert.match(collision.error, /Alt\+2/);
  assert.deepEqual([...keys.entries()], [['Alt+2', 'other']]);
  keys.delete('Alt+2');
  assert.equal(controller.enable().enabled, true);
  assert.equal(keys.size, 5);
  controller.disable();
  assert.equal(keys.size, 0);
  controller.dispose();
  assert.equal(screen.listenerCount('display-removed'), 0);
  assert.equal(controller.enable().enabled, false);
});

test('Alt+1–4 show one click-through graphic on chosen display; Alt+R refreshes independent overlays', async () => {
  const reloaded = [];
  const { controller, screen, displays, keys, windows, request } = setup({
    refreshHUD: () => reloaded.push('hud'), reloadOverlays: () => reloaded.push('other'),
  });
  controller.enable('32');
  for (let slot = 1; slot <= 4; slot++) {
    await keys.get('Alt+' + slot)();
    const current = windows.at(-1);
    assert.equal(controller.status().activeSlot, slot);
    assert.equal(current.options.x, -2560);
    assert.equal(current.options.focusable, false);
    assert.equal(current.clickThrough, true);
    assert.deepEqual(current.topmost, [true, 'screen-saver', 1]);
    assert.ok(current.shown && current.raised);
    assert.deepEqual(current.openHandler(), { action: 'deny' });
    assert.equal(windows.filter(w => !w.isDestroyed()).length, 1);
  }
  assert.deepEqual(request, [0, 1, 2, 3]);
  await keys.get('Alt+R')();
  assert.deepEqual(reloaded, ['hud','other']);
  assert.ok(windows.at(-1).reloaded);
  displays.pop();
  screen.emit('display-removed');
  assert.equal(controller.status().displayId, 'primary');
  assert.deepEqual(windows.at(-1).bounds, displays[0].bounds);
  await keys.get('Alt+4')();
  assert.equal(controller.status().activeSlot, null);
  assert.ok(windows.every(w => w.isDestroyed()));
  controller.dispose();
});

test('late lookups cannot resurrect a hidden or disabled graphic', async () => {
  let answer;
  const { controller, windows } = setup({ resolveGraphic: () => new Promise(resolve => { answer = resolve; }) });
  controller.enable();
  const loading = controller.toggle(1);
  await controller.toggle(1);
  answer('http://127.0.0.1:53557/graphics/0');
  await loading;
  const next = controller.toggle(2);
  controller.disable();
  answer('http://127.0.0.1:53557/graphics/1');
  await next;
  assert.equal(windows.length, 0);
  assert.equal(controller.status().activeSlot, null);
});

test('failed or external routes stay closed and failures reach operator', async () => {
  const { controller, windows } = setup({ resolveGraphic: () => 'https://other.invalid/private' });
  assert.match((await controller.toggle(1)).error, /Включите/);
  controller.enable();
  assert.ok((await controller.toggle(1)).error);
  assert.equal(windows.length, 0);
  controller.dispose();
});
