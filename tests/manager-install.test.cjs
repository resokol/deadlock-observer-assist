const test = require('node:test');
const assert = require('node:assert/strict');
const {uninstallPath} = require('../src/manager-install');

test('only accepts the Inno uninstaller in the registered installation directory', () => {
  const dir = 'C:\\Игры\\Deadlock HUD Manager';
  const exe = dir + '\\unins000.exe';
  const select = command => uninstallPath({InstallLocation:dir+'\\', UninstallString:command});
  assert.equal(select('"'+exe+'"'), exe);
  assert.equal(select(dir+'\\DeadlockHUDManager.exe'), null);
  assert.equal(select('C:\\Other\\unins000.exe'), null);
  assert.equal(select('"'+exe+'" /extra'), null);
  assert.equal(uninstallPath(null), null);
});
