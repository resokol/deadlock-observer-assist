'use strict';

const repo = 'resokol/deadlock-hud-manager-releases';
const products = {
  HUD:  {prefix:'v', version:'0.4.14'},
  POV:  {prefix:'dpm-v', version:'2.8.13'},
  Stat: {prefix:'dsm-v', version:'1.0.11'},
};

function managerRelease(id, version) {
  const product = products[id];
  const tag = product.prefix + version;
  const name = 'Deadlock-' + id + '-Manager-Setup-' + version + '.exe';
  return {latest:tag, url:'https://github.com/' + repo + '/releases/download/' + tag + '/' + name};
}

function isManager(entry) {
  return entry.repo === repo && Object.hasOwn(products, entry.id);
}

function knownRelease(entry) {
  const {prefix,version} = products[entry.id];
  const tag = String(entry.latest || '');
  const cached = tag.slice(prefix.length);
  const useCached = tag.startsWith(prefix) && /^\d+\.\d+\.\d+$/.test(cached) &&
    cached.localeCompare(version, 'en', {numeric:true}) > 0;
  return managerRelease(entry.id, useCached ? cached : version);
}

function createManagerCatalog(request) {
  let cached;
  let expires = 0;
  return async entry => {
    if (!cached || Date.now() >= expires) {
      expires = Date.now() + 60000;
      cached = request('repos/' + repo + '/releases?per_page=100').catch(error => ({reason:error.cause?.code || error.message || 'Ошибка соединения'}));
    }
    const releases = await cached;
    const fallback = knownRelease(entry);
    if (!Array.isArray(releases)) return {...fallback, offline:true, reason:releases?.reason || 'Некорректный ответ GitHub'};
    const {prefix} = products[entry.id];
    const tags = releases.filter(r => !r.draft && !r.prerelease && r.tag_name.startsWith(prefix))
      .map(r => ({version:r.tag_name.slice(prefix.length), assets:r.assets}))
      .filter(r => /^\d+\.\d+\.\d+$/.test(r.version) && r.assets.some(asset =>
        asset.browser_download_url === managerRelease(entry.id,r.version).url))
      .sort((a,b) => b.version.localeCompare(a.version,'en',{numeric:true}));
    return tags.length ? managerRelease(entry.id,tags[0].version) : fallback;
  };
}

module.exports = {isManager, knownRelease, createManagerCatalog};
