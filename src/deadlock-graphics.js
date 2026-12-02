'use strict';

// Routes and entry scripts from Deadlock HUD Manager 0.4.14's shipped web panels.
const DEADLOCK_HUD_ORIGIN = 'http://127.0.0.1:53557';
const POV_MATCH_URL = DEADLOCK_HUD_ORIGIN + '/api/v1/pov/match';
const graphics = [
  ['/stats/', 'stats.js'],
  ['/hero-stats/', 'hero-stats.js'],
  ['/player-card/', 'player-card.js'],
  ['/fight-recap/', 'fight-recap.js'],
];

async function verifyPage([route, script], request) {
  const url = DEADLOCK_HUD_ORIGIN + route;
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 2000);
  try {
    const response = await request(url, { signal: controller.signal, redirect: 'error', cache: 'no-store' });
    if (response.status !== 200 || !/^text\/html\b/i.test(response.headers.get('content-type') || '')) {
      throw Error('страница недоступна');
    }
    const chunks = [];
    let size = 0;
    for await (const chunk of response.body) {
      size += chunk.length;
      if (size > 128 * 1024) throw Error('неожиданный размер страницы');
      chunks.push(chunk);
    }
    const html = Buffer.concat(chunks).toString('utf8');
    if (!/<title>[^<]*Deadlock[^<]*<\/title>/i.test(html) || !html.includes('src="' + script + '"')) {
      throw Error('неизвестная страница');
    }
    return url;
  } catch (error) {
    throw Error('Графика Deadlock HUD недоступна (' + route + '). Откройте Deadlock HUD Manager 0.4.14 или новее и на вкладке «Статистика» нажмите «Копировать ссылку для OBS».', { cause: error });
  } finally {
    clearTimeout(timeout);
    controller.abort();
  }
}

async function resolveGraphic(index, request = fetch) {
  if (!Number.isInteger(index) || index < 0 || index >= graphics.length) throw Error('Неизвестный номер графики Deadlock');
  return verifyPage(graphics[index], request);
}

async function resolveBaseHUD(request = fetch) {
  return verifyPage(['/hud/', '/hud-active.js'], request);
}

module.exports = { DEADLOCK_HUD_ORIGIN, POV_MATCH_URL, resolveGraphic, resolveBaseHUD };
