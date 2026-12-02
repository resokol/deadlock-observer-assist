'use strict';

const repo = 'resokol/deadlock-hud-manager-releases';
const products = {
  HUD:  {prefix:'v', version:'0.4.19', size:274120482, sha256:'f6861a275d9430c6cfcae3300e26a4b12fbff6da12bfe5bade0c898e876cb0ef'},
  POV:  {prefix:'dpm-v', version:'2.8.14', size:270893947, sha256:'3c2a6c0567e6a61aaf5c2e962c4bd3d74163b4641a454403bfdca50257305d7d'},
  Stat: {prefix:'dsm-v', version:'1.0.12', size:73906759, sha256:'666bb3b8be6955fe66c2ffe752d322aa38917d3c3b6fe44e1cd3f98631423cd7'},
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
  const release = managerRelease(entry.id, useCached ? cached : version);
  const proof = useCached ? entry.verifiedRelease : products[entry.id];
  if (proof && (!useCached || proof.tag === release.latest) && /^[a-f0-9]{64}$/i.test(proof.sha256)) {
    release.verifiedRelease = {tag:release.latest, size:proof.size, sha256:proof.sha256};
  }
  return release;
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
    if (!tags.length) return fallback;
    const release = managerRelease(entry.id, tags[0].version);
    if (fallback.latest.localeCompare(release.latest, 'en', {numeric:true}) > 0 && fallback.verifiedRelease) return fallback;
    const asset = tags[0].assets.find(item => item.browser_download_url === release.url);
    const digest = /^sha256:([a-f0-9]{64})$/i.exec(asset.digest || '');
    if (digest) release.verifiedRelease = {tag:release.latest, sha256:digest[1], size:asset.size};
    else if (fallback.latest === release.latest) return fallback;
    return release;
  };
}

module.exports = {isManager, knownRelease, createManagerCatalog};
