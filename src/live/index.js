'use strict';

const http = require('node:http');
const fs = require('node:fs/promises');
const path = require('node:path');
const crypto = require('node:crypto');
const { normalize } = require('./normalize');
const { openBranding } = require('../branding');

const GAMES = ['cs2', 'dota2'];
const APP_IDS = { cs2: 730, dota2: 570 };
const MAX_BODY = 1024 * 1024;
const MAX_HISTORY = 180;
const ASSETS = new Map([
  ['overlay.html', 'text/html; charset=utf-8'], ['hud.css', 'text/css; charset=utf-8'],
  ['hud.js', 'text/javascript; charset=utf-8'], ['overlay.js', 'text/javascript; charset=utf-8'],
]);

async function readJson(file, fallback) {
  try { return JSON.parse(await fs.readFile(file, 'utf8')); }
  catch (error) {
    if (error.code === 'ENOENT' || error instanceof SyntaxError) return fallback;
    throw error;
  }
}

async function writeJson(file, value) {
  const temp = file + '.' + crypto.randomUUID() + '.tmp';
  try {
    await fs.writeFile(temp, JSON.stringify(value), { mode: 0o600 });
    await fs.rename(temp, file);
  } finally { await fs.rm(temp, { force: true }); }
}

function sameToken(provided, expected) {
  if (typeof provided !== 'string' || provided.length !== expected.length) return false;
  const bytes = Buffer.from(provided);
  return bytes.length === expected.length && crypto.timingSafeEqual(bytes, Buffer.from(expected));
}

function streamWrite(res, data) {
  if (res.destroyed || res.writableLength > MAX_BODY) return res.destroy();
  res.write(data);
}

async function readBody(req) {
  let size = 0;
  const chunks = [];
  for await (const chunk of req.iterator({ destroyOnReturn: false })) {
    size += chunk.length;
    if (size > MAX_BODY) throw Object.assign(new Error('Body too large'), { status: 413 });
    chunks.push(chunk);
  }
  try { return JSON.parse(Buffer.concat(chunks).toString('utf8')); }
  catch { throw Object.assign(new Error('Invalid JSON'), { status: 400 }); }
}

function gameConfig(game, baseURL, token) {
  const data = game === 'cs2'
    ? ['provider','map','round','player_id','player_state','player_weapons','player_match_stats',
      'allplayers_id','allplayers_state','allplayers_match_stats','allplayers_weapons','phase_countdowns','bomb']
    : ['provider','map','player','hero','items','abilities'];
  return [
    '"Constellation ' + (game === 'cs2' ? 'CS2' : 'Dota 2') + '"', '{',
    '  "uri" "' + baseURL + '/' + game + '/gsi"', '  "timeout" "5.0"',
    '  "buffer" "0.0"', '  "throttle" "0.02"', '  "heartbeat" "5.0"',
    '  "auth" { "token" "' + token + '" }', '  "data"', '  {',
    ...data.map(key => '    "' + key + '" "1"'), '  }', '}', '',
  ].join('\r\n');
}

async function startService(dataDir, { port = 39861 } = {}) {
  const dir = path.join(dataDir, 'live');
  await fs.mkdir(dir, { recursive: true, mode: 0o700 });
  const tokenPath = path.join(dir, 'tokens.json');
  const savedTokens = await readJson(tokenPath, {});
  const tokens = { ...savedTokens };
  for (const game of GAMES) {
    if (!/^[a-f0-9]{64}$/.test(tokens[game])) tokens[game] = crypto.randomBytes(32).toString('hex');
  }
  await writeJson(tokenPath, tokens);
  const stores = {};
  for (const game of GAMES) {
    const history = await readJson(path.join(dir, game + '-history.json'), []);
    const layout = await readJson(path.join(dir, game + '-layout.json'), null);
    stores[game] = {
      samples: Array.isArray(history) ? history.filter(s => s?.game === game && Array.isArray(s.players)).slice(-MAX_HISTORY) : [],
      layout, latest: null, clients: new Set(), dirty: false, writes: Promise.resolve(), layoutWrites: Promise.resolve(),
    };
  }
  function storeFor(game) {
    if (!GAMES.includes(game)) throw new Error('Unknown game');
    return stores[game];
  }
  function historyFor(game) {
    const { samples, latest } = storeFor(game);
    if (!latest || latest === samples.at(-1)) return samples.slice();
    return [...samples.slice(1 - MAX_HISTORY), latest];
  }
  function flush(game) {
    const store = stores[game];
    if (store.dirty) {
      store.dirty = false;
      const history = historyFor(game);
      store.writes = store.writes.catch(() => {}).then(() => writeJson(path.join(dir, game + '-history.json'), history));
    }
    return store.writes;
  }
  function accept(game, body) {
    const state = normalize(game, body);
    const store = stores[game];
    const prev = store.samples.at(-1);
    if (!prev || state.receivedAt - prev.receivedAt >= 15000 || prev.phase !== state.phase ||
        prev.round !== state.round || prev.matchId !== state.matchId || prev.score.join() !== state.score.join()) {
      store.samples.push(state);
      if (store.samples.length > MAX_HISTORY) store.samples.shift();
    }
    store.latest = state;
    store.dirty = true;
    const event = 'data: ' + JSON.stringify(state) + '\n\n';
    for (const client of store.clients) streamWrite(client, event);
  }
  async function setLayout(game, layout) {
    const store = storeFor(game);
    if (!layout || layout.version !== 1 || !Array.isArray(layout.blocks) || layout.blocks.length > 64 ||
        Buffer.byteLength(JSON.stringify(layout)) > 32768) throw new Error('Invalid layout');
    const copy = JSON.parse(JSON.stringify(layout));
    store.layoutWrites = store.layoutWrites.catch(() => {}).then(async () => {
      await writeJson(path.join(dir, game + '-layout.json'), copy);
      store.layout = copy;
      for (const client of store.clients) streamWrite(client, 'event: layout\ndata: ' + JSON.stringify(copy) + '\n\n');
    });
    await store.layoutWrites;
  }
  let brandingDb;
  const branding = () => brandingDb ||= openBranding(dataDir);
  function brandingChanged(game) {
    if(!stores[game]) return;
    const event='event: branding\ndata: '+JSON.stringify(branding().sides(game))+'\n\n';
    for(const client of stores[game].clients) streamWrite(client,event);
  }
  let baseURL;
  let closed = false;
  async function handle(req, res) {
    const end = (status, data, mime = 'text/plain; charset=utf-8') => {
      res.writeHead(status, { 'Content-Type': mime });
      res.end(data);
    };
    res.setHeader('Cache-Control', 'no-store');
    res.setHeader('X-Content-Type-Options', 'nosniff');
    if (!baseURL || req.headers.host !== new URL(baseURL).host) return end(403, 'Invalid host');
    const pathname = new URL(req.url, baseURL).pathname;
    const publicBrand = req.method === 'GET' && pathname.startsWith('/branding/');
    const origin = req.headers.origin;
    if (origin && origin !== baseURL && !(req.method === 'GET' && origin === 'null') && !(publicBrand && /^http:\/\/(127\.0\.0\.1|localhost)(:\d+)?$/.test(origin))) return end(403, 'Invalid origin');
    if (origin && req.method === 'GET') {
      res.setHeader('Access-Control-Allow-Origin', origin);
      res.setHeader('Vary', 'Origin');
    }
    if(publicBrand) {
      const match = /^\/branding\/(cs2|dota2|deadlock)(?:\/logo\/([a-f0-9-]{36})\/([a-f0-9-]{36})\.png)?$/.exec(pathname);
      if(!match) return end(404,'Unknown team');
      const [,game,id,revision]=match;
      if(!id) return end(200,JSON.stringify(branding().sides(game)),'application/json');
      const image=branding().image(game,id,revision);
      if(!image) return end(404,'Unknown logo');
      res.setHeader('Cache-Control','private, max-age=31536000, immutable');
      return end(200,image,'image/png');
    }
    if (pathname.startsWith('/studio/') && req.method === 'GET') {
      const file = pathname.slice(8) || 'overlay.html';
      if (!ASSETS.has(file)) return end(404, 'Unknown asset');
      const data = await fs.readFile(path.join(__dirname, '../studio', file));
      return end(200, data, ASSETS.get(file));
    }
    const match = /^\/(cs2|dota2)\/(gsi|history|layout|events)$/.exec(pathname);
    if (!match) return end(404, 'Unknown endpoint');
    const [, game, action] = match;
    const store = stores[game];
    if (action === 'gsi') {
      if (req.method !== 'POST') return end(405, 'POST required');
      if (Number(req.headers['content-length']) > MAX_BODY) return end(413, 'Body too large');
      const body = await readBody(req);
      if (!sameToken(body?.auth?.token, tokens[game])) return end(403, 'Invalid token');
      if (body.provider?.appid != null && Number(body.provider.appid) !== APP_IDS[game]) return end(400, 'Wrong game');
      if (!['map','player','allplayers','hero','provider','round'].some(k => body[k] && typeof body[k] === 'object')) return end(400, 'Missing game state');
      accept(game, body);
      return end(200, 'OK');
    }
    if (req.method !== 'GET') return end(405, 'GET required');
    if (action === 'history' || action === 'layout') {
      return end(200, JSON.stringify(action === 'history' ? historyFor(game) : store.layout), 'application/json');
    }
    if (store.clients.size >= 32) return end(503, 'Stream limit reached');
    res.writeHead(200, { 'Content-Type': 'text/event-stream', Connection: 'keep-alive' });
    streamWrite(res, ': connected\n\n');
    store.clients.add(res);
    res.on('close', () => store.clients.delete(res));
    if (store.latest) streamWrite(res, 'data: ' + JSON.stringify(store.latest) + '\n\n');
  }
  const server = http.createServer({ requestTimeout: 15000, headersTimeout: 10000 }, (req, res) => {
    handle(req, res).catch(err => {
      if (res.headersSent || res.destroyed) return res.destroy();
      res.writeHead(err.status || (err.code === 'ENOENT' ? 404 : 500), { Connection: 'close' });
      res.end(err.status ? err.message : 'Request failed');
    });
  });
  server.maxConnections = 96;
  await new Promise((resolve, reject) => {
    server.once('error', reject);
    server.listen(port, '127.0.0.1', resolve);
  });
  baseURL = 'http://127.0.0.1:' + server.address().port;
  const timer = setInterval(() => {
    for (const game of GAMES) {
      for (const client of stores[game].clients) streamWrite(client, ': heartbeat\n\n');
      flush(game).catch(() => { stores[game].dirty = true; });
    }
  }, 15000);
  timer.unref();
  return {
    baseURL, branding, brandingChanged,
    config(game) {
      storeFor(game);
      return gameConfig(game, baseURL, tokens[game]);
    },
    getLayout: game => storeFor(game).layout, setLayout,
    async close() {
      if (closed) return;
      closed = true;
      clearInterval(timer);
      for (const store of Object.values(stores)) for (const client of store.clients) client.end();
      const stopped = new Promise((resolve, reject) => server.close(err => err ? reject(err) : resolve()));
      server.closeAllConnections();
      await stopped;
      brandingDb?.close();
      await Promise.all(GAMES.flatMap(game => [flush(game), stores[game].layoutWrites]));
    },
  };
}

module.exports = { startService };
