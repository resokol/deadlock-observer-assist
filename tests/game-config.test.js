'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs/promises');
const os = require('node:os');
const path = require('node:path');
const { installGameConfig } = require('../src/game-config');

async function fakeGame(t, game) {
  const root = await fs.mkdtemp(path.join(os.tmpdir(), 'constellation-test-'));
  t.after(() => fs.rm(root, {force:true, recursive:true}));
  const cfg = path.join(root, 'game', game, 'cfg');
  await fs.mkdir(cfg, {recursive:true});
  return {root, cfg};
}

for (const [game, content] of [['cs2','csgo'], ['dota2','dota']]) {
  test(game + ' installs control and GSI files, supports repeat install and token refresh', async t => {
    const {root, cfg} = await fakeGame(t, content);
    const result = await installGameConfig(game, root, '"GSI" {}\n');
    const [hide, restore, listener] = result.files;
    assert.equal(path.dirname(listener), game === 'cs2' ? cfg : path.join(cfg,'gamestate_integration'));
    assert.equal(await fs.readFile(hide, 'utf8').then(s => s.split('\n')[1]), game === 'cs2' ? 'cl_draw_only_deathnotices 1' : 'hud_toggle_visibility');
    assert.equal(await fs.readFile(restore, 'utf8').then(s => s.split('\n')[1]), game === 'cs2' ? 'cl_draw_only_deathnotices 0' : 'hud_toggle_visibility');
    await installGameConfig(game, root, '"GSI" {}\n');
    await installGameConfig(game, root, '"GSI2" {}\n');
    assert.match(await fs.readFile(listener, 'utf8'), /"GSI2"/);
    await fs.appendFile(restore, '// operator edit');
    await assert.rejects(installGameConfig(game, root, 'third'), /переименуйте/);
    assert.match(await fs.readFile(listener, 'utf8'), /"GSI2"/);
  });
}
test('wrong root and conflicting file leave existing configuration intact', async t => {
  const {root,cfg} = await fakeGame(t,'csgo');
  await assert.rejects(installGameConfig('dota2',root,'body'), /корневую/);
  const foreign = path.join(cfg,'gamestate_integration_constellation.cfg');
  await fs.writeFile(foreign, 'other');
  await assert.rejects(installGameConfig('cs2',root,'body'), /переименуйте/);
  assert.deepEqual(await fs.readdir(cfg), [path.basename(foreign)]);
  assert.equal(await fs.readFile(foreign,'utf8'), 'other');
});
