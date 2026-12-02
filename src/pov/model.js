'use strict';

const PovModel = (() => {
  const games = ['cs2', 'dota2', 'manual'];

  function emptySettings() {
    return { endpoint: 'http://127.0.0.1:8088', profiles: { cs2: [], dota2: [], manual: [] }, outputs: Object.fromEntries(games.map(game => [game, {target: '', layer: 1}])) };
  }

  function vmixUrl(endpoint, action, source, destination) {
    let url;
    try {
      url = new URL(endpoint);
    } catch {
      throw new Error('Проверьте адрес vMix. Пример: http://127.0.0.1:8088');
    }
    if (!['http:', 'https:'].includes(url.protocol) || url.username || url.password ||
        !['', '/', '/api', '/api/'].includes(url.pathname) || url.search || url.hash) {
      throw new Error('Введите адрес Web Controller с протоколом HTTP или HTTPS и портом.');
    }
    url.pathname = '/api/';
    if (action !== undefined) {
      if (!['Cut', 'PreviewInput', 'SetLayer'].includes(action)) throw new Error('Неизвестная команда vMix.');
      if (typeof source !== 'string' || !source.trim()) throw new Error('Укажите вход vMix.');
      url.searchParams.set('Function', action);
      if (action === 'SetLayer') {
        if (!uuid.test(destination?.target || '') || !validLayer(destination.layer) || !/^[1-9]\d*$/.test(source)) {
          throw new Error('Проверьте назначение слоя композиции.');
        }
        url.searchParams.set('Input', destination.target);
        url.searchParams.set('Value', destination.layer + ',' + source);
      } else {
        url.searchParams.set('Input', source.trim());
      }
    }
    return url;
  }

  const uuid = /^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/i;
  const validLayer = layer => Number.isInteger(layer) && layer >= 1 && layer <= 10;

  function resolveInput(inputs, reference) {
    const field = uuid.test(reference) ? 'key' : /^\d+$/.test(reference) ? 'number' : 'title';
    const matches = inputs.filter(input => field === 'key'
      ? input.key.toLowerCase() === reference.toLowerCase() : input[field] === reference);
    if (matches.length !== 1 || !uuid.test(matches[0].key)) {
      throw new Error('Вход «' + reference + '» отсутствует или неоднозначен. Выберите его ключ из списка vMix.');
    }
    return matches[0];
  }

  function layerAssignment(inputs, output, camera) {
    if (!output.target) throw new Error('Укажите вход композиции в настройках слоя.');
    const target = resolveInput(inputs, output.target);
    const source = resolveInput(inputs, camera.source);
    if (source.key.toLowerCase() === target.key.toLowerCase()) {
      throw new Error('Для камеры и композиции нужны разные входы.');
    }
    return {source: source.number.replace(/^0+/, ''), target: target.key, layer: output.layer};
  }

  function matchCamera(cameras, focusId) {
    if (focusId == null || String(focusId).trim() === '') return null;
    return cameras.find(camera => camera.player === String(focusId)) || null;
  }

  function settings(value) {
    const endpoint = vmixUrl(value?.endpoint).origin;
    const profiles = {};
    const outputs = {};
    for (const game of games) {
      const output = value.outputs?.[game] ?? {target: '', layer: 1};
      if (typeof output.target !== 'string' || !validLayer(output.layer)) {
        throw new Error('Укажите слой композиции от 1 до 10.');
      }
      outputs[game] = {target: output.target.trim(), layer: output.layer};
      const rows = value?.profiles?.[game];
      if (!Array.isArray(rows)) throw new Error('Некорректный список камер.');
      const ids = new Set();
      const players = new Set();
      profiles[game] = rows.map(row => {
        if (!row || ['id', 'label', 'source', 'player'].some(k => typeof row[k] !== 'string')) {
          throw new Error('Проверьте описание камеры.');
        }
        const {id, label, source, player} = Object.fromEntries(
          ['id', 'label', 'source', 'player'].map(k => [k, row[k].trim()])
        );
        if (!id || !label || !source) throw new Error('Укажите название камеры и вход vMix.');
        if (ids.has(id) || (player && players.has(player))) {
          throw new Error('Для одного игрока можно назначить только одну камеру.');
        }
        ids.add(id);
        players.add(player);
        return {id, label, source, player};
      });
    }
    return { endpoint, profiles, outputs };
  }

  return { games, emptySettings, vmixUrl, layerAssignment, matchCamera, settings };
})();
if (typeof module !== 'undefined') module.exports = PovModel;
