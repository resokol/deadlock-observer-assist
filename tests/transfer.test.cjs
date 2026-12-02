const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs/promises');
const os = require('node:os');
const path = require('node:path');
const {createHash} = require('node:crypto');
const {downloadFile,runInstaller} = require('../src/transfer');
const {downloadLauncher} = require('../src/launcher-update');
const {createManagerCatalog,knownRelease} = require('../src/manager-releases');

async function folder(t) {
  const temp = await fs.mkdtemp(path.join(os.tmpdir(), 'constellation-transfer-'));
  t.after(() => fs.rm(temp, {recursive:true,force:true}));
  return temp;
}
const data = Buffer.from('new installer bytes');
const digest = createHash('sha256').update(data).digest('hex');

test('self-update selects its exact official checksum and reports actual transfer and disk verification', async t => {
  const temp = await folder(t);
  const events = [];
  const name = 'Esports-Tools-Constellation-Setup-0.4.0.exe';
  const response = async url => {
    assert.equal(new URL(url).origin,'https://raw.githubusercontent.com');
    if (url.endsWith('.txt')) return new Response(digest + '  ' + name + '\r\n');
    return new Response(data);
  };
  const dest = await downloadLauncher('0.4.0', temp, response, event => events.push(event));
  assert.deepEqual(await fs.readFile(dest),data);
  assert.deepEqual(events.at(-1),{stage:'verify',received:data.length,total:data.length});
  assert.deepEqual(events.findLast(event => event.stage === 'download'),{stage:'download',received:data.length,total:null});
  await assert.rejects(downloadLauncher('0.4.1',temp,response,() => {}),/SHA-256/);
});

test('wrong checksum and truncated files preserve the last completed download', async t => {
  const temp = await folder(t);
  const dest = path.join(temp,'setup.exe');
  await fs.writeFile(dest,'old');
  for (const proof of [{sha256:'f'.repeat(64)}, {size:data.length+1}]) {
    await assert.rejects(downloadFile('https://example.local',dest,{
      request:async () => new Response(data), report:() => {}, ...proof
    }));
    assert.equal(await fs.readFile(dest,'utf8'),'old');
    assert.deepEqual(await fs.readdir(temp),['setup.exe']);
  }
});

test('wait stage follows OS spawn and failures propagate after actual installer exit',async () => {
  const stages = [];
  await assert.rejects(runInstaller(process.execPath,['-e','process.exit(7)'], event => stages.push(event.stage)),/7/);
  assert.deepEqual(stages,['launch','waiting']);
});

test('manager catalog ties digest to the selected official version and keeps it available offline',async () => {
  const url = knownRelease({id:'HUD',latest:'v1.0.0'}).url;
  const catalog = createManagerCatalog(async () => [{tag_name:'v1.0.0',assets:[{browser_download_url:url,digest:'sha256:'+digest,size:data.length}]}]);
  const release = await catalog({id:'HUD'});
  assert.deepEqual(knownRelease({id:'HUD',...release}).verifiedRelease,{tag:'v1.0.0',sha256:digest,size:data.length});
  assert.equal(knownRelease({id:'HUD',latest:'v1.1.0',verifiedRelease:release.verifiedRelease}).verifiedRelease,undefined);
});
