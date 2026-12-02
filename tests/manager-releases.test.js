const test = require('node:test');
const assert = require('node:assert/strict');
const {isManager, knownRelease, createManagerCatalog} = require('../src/manager-releases');

test('403 on startup shares one check and leaves all installers available', async () => {
  let calls = 0;
  const catalog = createManagerCatalog(async () => { calls++; throw Error('GitHub HTTP 403'); });
  const result = await Promise.all(['HUD','Stat','POV'].map(id => catalog({id})));
  assert.equal(calls, 1);
  assert.ok(result.every(r => r.reason === 'GitHub HTTP 403'));
  assert.deepEqual(result.map(r => [r.latest, r.offline]), [
    ['v0.4.18',true], ['dsm-v1.0.11',true], ['dpm-v2.8.13',true],
  ]);
  assert.equal(result[0].url, 'https://github.com/resokol/deadlock-hud-manager-releases/releases/download/v0.4.18/Deadlock-HUD-Manager-Setup-0.4.18.exe');
});

test('install preserves a newer known official release even when GitHub is unavailable', () => {
  assert.equal(knownRelease({id:'Stat',latest:'dsm-v1.1.0'}).latest, 'dsm-v1.1.0');
  assert.equal(knownRelease({id:'HUD',latest:'dpm-v2.8.13'}).latest, 'v0.4.18');
  assert.equal(isManager({id:'HUD',repo:'example/custom'}),false);
});

test('a stale successful catalog cannot downgrade the pinned public installer', async () => {
  const catalog = createManagerCatalog(async () => [{draft:false, prerelease:false, tag_name:'v0.4.12',
    assets:[{browser_download_url:'https://github.com/resokol/deadlock-hud-manager-releases/releases/download/v0.4.12/Deadlock-HUD-Manager-Setup-0.4.12.exe'}]}]);
  const result = await catalog({id:'HUD'});
  assert.equal(result.latest, knownRelease({id:'HUD'}).latest);
  assert.match(result.verifiedRelease.sha256, /^[a-f0-9]{64}$/);
});
