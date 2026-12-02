'use strict';

const repo = 'resokol/deadlock-hud-manager-releases';
const products = {
  HUD:  {prefix:'v', version:'0.4.18', size:274031400, sha256:'bba52d54ea9541ad4c3b0c27af6345c42b4f69ab7b4bee170d093d76f53c1014'},
  POV:  {prefix:'dpm-v', version:'2.8.13', size:270797850, sha256:'1891a81433fb6f281c4092b67a6d83f27b6d5949fa0af40add966586629855c5'},
  Stat: {prefix:'dsm-v', version:'1.0.11', size:76282662, sha256:'eba3eba56043246d7ced5b7ebbeb0093effcdf17da4390fe6bddf0d7a8095b68'},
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
