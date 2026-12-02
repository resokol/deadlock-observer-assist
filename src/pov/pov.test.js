'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs/promises');
const os = require('node:os');
const path = require('node:path');
const http = require('node:http');
const { pathToFileURL } = require('node:url');
const { games, emptySettings, settings, matchCamera, vmixUrl } = require('./model');
const { registerPov } = require('./main');

test('each profile has its own mappings, preserving Steam IDs as strings', () => {
  const config = emptySettings();
  const camera = {id: '1', label: 'Игрок', player: '76561198000000001', source: 'Камера 1'};
  config.profiles.cs2.push(camera);
  config.profiles.dota2.push({...camera, source: 'B'});
  const saved = settings(config);
  assert.equal(matchCamera(saved.profiles.cs2, camera.player).source, 'Камера 1');
  assert.equal(matchCamera(saved.profiles.dota2, camera.player).source, 'B');
  assert.equal(matchCamera(saved.profiles.cs2, '76561198000000002'), null);
  assert.equal(matchCamera([{player: ''}], null), null);
  config.profiles.cs2.push({...camera, id: '2'});
  assert.throws(() => settings(config));
  assert.deepEqual(Object.keys(saved.profiles), games);
});

test('vMix URLs encode source and allow only controller actions', () => {
  const input = 'Игрок #2 & POV';
  const url = vmixUrl('http://localhost:8088/api/', 'Cut', input);
  assert.equal(url.pathname, '/api/');
  assert.equal(url.searchParams.get('Function'), 'Cut');
  assert.equal(url.searchParams.get('Input'), input);
  assert.equal(vmixUrl('https://localhost').search, '');
  assert.throws(() => vmixUrl('file:///etc/hosts'));
  assert.throws(() => vmixUrl('http://localhost', 'RemoveInput', '1'));
  assert.throws(() => vmixUrl('http://localhost', 'Cut', ''));
});

test('trusted IPC persists edits and reaches the Web Controller', async t => {
  const dir = await fs.mkdtemp(path.join(os.tmpdir(), 'pov-test-'));
  t.after(() => fs.rm(dir, {recursive:true, force:true}));
  const calls = new Map();
  registerPov({handle: (key, fn) => calls.set(key, fn)}, dir);
  const event = {senderFrame:{url:pathToFileURL(path.join(__dirname, 'index.html')).href + '?game=cs2'}};
  const invoke = (key, ...args) => calls.get('pov:' + key)(event, ...args);
  const config = await invoke('load');
  assert.deepEqual(config, emptySettings());
  assert.throws(() => calls.get('pov:load')({senderFrame:{url:'https://example.com'}}));
  const requests = [];
  const server = http.createServer((req, res) => {
    requests.push(new URL(req.url, 'http://localhost'));
    res.end('<vmix><inputs/></vmix>');
  });
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  t.after(() => { server.closeAllConnections(); return new Promise(resolve => server.close(resolve)); });
  config.endpoint = 'http://127.0.0.1:' + server.address().port;
  await invoke('save', config);
  assert.deepEqual(await invoke('load'), config);
  assert.match(await invoke('inputs', config.endpoint), /<vmix>/);
  await invoke('switch', config.endpoint, 'PreviewInput', 'Источник & 2');
  assert.equal(requests[1].searchParams.get('Function'), 'PreviewInput');
  assert.equal(requests[1].searchParams.get('Input'), 'Источник & 2');
  const png = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII=', 'base64');
  const id = await invoke('store-photo', png);
  assert.match(id, /^[0-9a-f]{64}\.png$/);
  assert.equal(await invoke('store-photo', png), id);
  assert.equal(await invoke('photo-preview', id), 'data:image/png;base64,' + png.toString('base64'));
  await invoke('add-photo', config.endpoint, id);
  assert.equal(requests[2].searchParams.get('Function'), 'AddInput');
  assert.equal(requests[2].searchParams.get('Value'), 'Image|' + path.join(dir,'pov-photos',id));
  await assert.rejects(invoke('add-photo', 'http://vmix.example:8088', id));
  await assert.rejects(invoke('photo-preview', '../tokens.json'));
  config.profiles.manual.push({id:'player', label:'Alice', player:'', source:'', photo:id, photoOnly:true, photoInput:''});
  await invoke('save', config);
  assert.deepEqual(await invoke('load'), config);
});

test('SetLayer resolves the composition key and camera number using the current vMix preset', () => {
  const { layerAssignment } = require('./model');
  const target = '11111111-1111-1111-1111-111111111111';
  const key = 'aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee';
  const inputs = [
    {key:target, number:'1', title:'Композиция'}, {key, number:'008', title:'Игрок'}
  ];
  const output = {target:'Композиция', layer:2};
  const camera = {source:key.toUpperCase()};
  const assignment = layerAssignment(inputs, output, camera);
  const url = vmixUrl('http://localhost:8088', 'SetLayer', assignment.source, assignment);
  assert.deepEqual(Object.fromEntries(url.searchParams), {Function:'SetLayer',Input:target,Value:'2,8'});
  assert.throws(() => layerAssignment(inputs, output, {source:'1'}));
  assert.throws(() => layerAssignment([...inputs, inputs[0]], output, camera));
  assert.throws(() => vmixUrl('http://localhost', 'SetLayer', '8', {target, layer:11}));
  const config = emptySettings();
  delete config.outputs;
  assert.deepEqual(settings(config).outputs.cs2, {target:'',layer:1});
});

test('photo output can replace an absent camera, be forced, or use an existing remote vMix image', () => {
  const {imagePlan} = require('./model');
  const local = 'http://127.0.0.1:8088';
  const remote = 'http://192.168.1.100:8088';
  const photo = 'd'.repeat(64) + '.png';
  const live = {key:'11111111-1111-1111-1111-111111111111', number:'1', title:'Camera'};
  const still = {key:'22222222-2222-2222-2222-222222222222', number:'2', title:'Portrait', shortTitle:photo};
  const row = {source:'Camera', photo, photoInput:'', photoOnly:false};
  assert.deepEqual(imagePlan([live,still],row,local), {input:live});
  assert.deepEqual(imagePlan([still],row,local), {input:still});
  assert.deepEqual(imagePlan([],row,local), {importPhoto:photo});
  assert.deepEqual(imagePlan([live,still],{...row,photoOnly:true},local), {input:still});
  assert.deepEqual(imagePlan([live,still],{...row,photoOnly:true,photoInput:'Portrait'},remote), {input:still});
  assert.throws(() => imagePlan([],row,remote), /удалённого/);
});

test('Deadlock profile reads native observed portrait, stabilizes identity, and migrates existing profiles', () => {
  const {normalizeDeadlock} = require('./deadlock');
  const config = emptySettings();
  delete config.profiles.deadlock;
  delete config.outputs.deadlock;
  assert.deepEqual(settings(config).profiles.deadlock, []);
  const names = Array.from({length:12}, (_,i) => i === 9 ? 'Alice' : 'Peer' + (i + 1));
  const packet = {version:1, status:'live', panorama_match_id:'10',
    panorama_slots:Object.fromEntries(names.map((name,i) => [i+1,name])),
    panorama_observed_slot:10, panorama_roster:null};
  const preRoster = normalizeDeadlock(packet);
  assert.equal(preRoster.focusId, 'name:alice');
  packet.panorama_roster = {matchId:'10',teams:[{players:[{name:'Alice',accountId:'1234'}]}]};
  let snap = normalizeDeadlock(packet);
  assert.equal(snap.focusId, '1234');
  const cameras = [{player:'name:alice',source:'1'}, {player:'1234',source:'2'}];
  assert.equal(matchCamera(cameras, snap.focusId,snap.focusAliases).source, '2');
  assert.equal(matchCamera(cameras.slice(0,1), snap.focusId,snap.focusAliases).source, '1');
  packet.panorama_slots[1] = 'Alice';
  assert.equal(normalizeDeadlock(packet).focusId, 'slot:10');
  packet.panorama_observed_slot = null;
  assert.equal(normalizeDeadlock(packet).focusId, null);
  assert.equal(normalizeDeadlock({version:1,status:'waiting'}).live,false);
});
