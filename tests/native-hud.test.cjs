'use strict';

const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs/promises');
const os = require('node:os');
const path = require('node:path');
const crypto = require('node:crypto');
const { launchNativeHUD } = require('../src/native-hud');

test('packaged starter matches the Python Software Foundation artifact', async () => {
  const file = path.join(__dirname, '../native-hud/runtime/python.exe');
  const hash = crypto.createHash('sha256').update(await fs.readFile(file)).digest('hex');
  assert.equal(hash, '4d6f5f81a4bca11191c4c7c6b43632694d0a4ce74e068619d8fdc161d469859a');
});

test('unsupported installation leaves the selected files intact and creates no runtime', async t => {
  const root = await fs.mkdtemp(path.join(os.tmpdir(), 'native-hud-test-'));
  t.after(() => fs.rm(root, { force: true, recursive: true }));
  const executable = path.join(root, 'Deadlock HUD Manager.exe');
  await fs.writeFile(executable, 'some other application');
  await assert.rejects(launchNativeHUD(executable, { dataDir: path.join(root, 'data') }), /0\.4\.14/);
  assert.deepEqual(await fs.readdir(root), ['Deadlock HUD Manager.exe']);
});
