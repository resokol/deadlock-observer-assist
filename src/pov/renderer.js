'use strict';

const $ = id => document.getElementById(id);
const query = new URLSearchParams(location.search);
const api = window.pov;
let config;
let game = PovModel.games.includes(query.get('game')) ? query.get('game') : 'manual';
let stream;
let state = {};
let editing;
let generation = 0;
let queued = Promise.resolve();
let switchNumber = 0;
let autoSource = '';
let playersSignature = '';

function notice(message, error = false) {
  $('notice').textContent = message;
  $('notice').classList.toggle('error', error);
}

function showError(error) {
  notice(String(error.message || error).replace(/^Error invoking remote method '[^']+': Error: /, ''), true);
}

function listen(element, event, task) {
  element.addEventListener(event, e => Promise.resolve().then(() => task(e)).catch(showError));
}

function resetAuto() {
  $('auto').checked = false;
  generation++;
  autoSource = '';
}

function button(label, task) {
  const b = document.createElement('button');
  b.textContent = label;
  listen(b, 'click', task);
  return b;
}

function renderCameras() {
  const rows = config.profiles[game];
  $('empty').hidden = rows.length > 0;
  $('cameras').replaceChildren(...rows.map(camera => {
    const row = document.createElement('li');
    row.className = 'camera';
    const info = document.createElement('div');
    info.className = 'camera-info';
    const title = document.createElement('strong');
    title.textContent = camera.label;
    const detail = document.createElement('small');
    detail.textContent = 'vMix · ' + camera.source + (camera.player ? '  /  ID ' + camera.player : '');
    info.append(title, detail);

    const actions = document.createElement('div');
    actions.className = 'actions';
    actions.append(
      button('На слой', () => { resetAuto(); return send(camera, 'SetLayer'); }),
      button('Превью', () => send(camera, 'PreviewInput')),
      button('В эфир', () => { resetAuto(); return send(camera, 'Cut'); }),
      button('Изменить', () => edit(camera)),
      button('Удалить', () => remove(camera))
    );
    row.append(info, actions);
    return row;
  }));
}

function send(camera, action, automatic = false) {
  const version = generation;
  const number = automatic ? ++switchNumber : switchNumber;
  const endpoint = config.endpoint;
  const output = config.outputs[game];
  const current = () => version === generation && (!automatic || number === switchNumber);
  const task = queued.then(async () => {
    if (!current()) return;
    try {
      if (action === 'SetLayer') {
        if (!output.target) throw new Error('Сохраните вход композиции и номер слоя.');
        const inputs = await readInputs(endpoint);
        if (!current()) return;
        const assignment = PovModel.layerAssignment(inputs, output, camera);
        await api.switch(endpoint, action, assignment.source, assignment);
      } else {
        await api.switch(endpoint, action, camera.source);
      }
      const labels = {SetLayer: 'Слой POV · ', Cut: 'В эфире · ', PreviewInput: 'Превью · '};
      if (current()) notice(labels[action] + camera.label);
    } catch (error) {
      if (current()) {
        if (automatic) resetAuto();
        showError(error);
      }
    }
  });
  queued = task.catch(showError);
  return task;
}

function follow() {
  if (!$('auto').checked) return;
  const camera = PovModel.matchCamera(config.profiles[game], state.focusId);
  if (!camera) {
    autoSource = '';
    switchNumber++;
    return;
  }
  if (camera.source === autoSource) return;
  autoSource = camera.source;
  send(camera, 'SetLayer', true);
}

function setOptions(id, items) {
  $(id).replaceChildren(...items.map(([value, label]) => {
    const option = document.createElement('option');
    option.value = value;
    option.label = label;
    return option;
  }));
}

function acceptState(next) {
  state = next;
  const players = Array.isArray(state.players) ? state.players : [];
  const options = players.filter(p => p.id != null).map(p => [String(p.id), String(p.name || p.id)]);
  const signature = JSON.stringify(options);
  if (signature !== playersSignature) {
    setOptions('players', options);
    playersSignature = signature;
  }
  const watched = options.find(([id]) => id === String(state.focusId));
  $('focus').textContent = state.focusId != null
    ? 'Наблюдатель · ' + (watched?.[1] || state.focusId)
    : 'Игра ещё не передала ID наблюдаемого игрока.';
  follow();
}

function connect() {
  $('target').value = config.outputs[game].target;
  $('layer').value = config.outputs[game].layer;
  stream?.close();
  stream = null;
  resetAuto();
  state = {};
  playersSignature = '';
  setOptions('players', []);
  $('focus').textContent = '';
  $('auto').disabled = true;
  if (game === 'manual') {
    $('feedState').textContent = 'Для ручного переключения выберите «На слой» у камеры.';
    return;
  }
  if (!query.get('base')) {
    $('feedState').textContent = 'Приёмник игровых данных недоступен. Ручное управление активно.';
    return;
  }
  const events = new EventSource(new URL('/' + game + '/events', query.get('base')));
  stream = events;
  $('feedState').textContent = 'Подключение к приёмнику…';
  events.onopen = () => {
    if (stream !== events) return;
    $('auto').disabled = false;
    $('feedState').textContent = 'Соединение с приёмником установлено.';
  };
  events.onmessage = event => {
    if (stream !== events) return;
    try {
      const next = JSON.parse(event.data);
      if (next.game === game) acceptState(next);
    } catch (error) { showError(error); }
  };
  events.onerror = () => {
    if (stream !== events) return;
    resetAuto();
    $('auto').disabled = true;
    acceptState({});
    $('feedState').textContent = 'Соединение потеряно. Ожидаем приёмник…';
  };
}

function edit(camera) {
  editing = camera?.id || null;
  $('editorTitle').textContent = editing ? 'Изменить камеру' : 'Добавить камеру';
  $('label').value = camera?.label || '';
  $('player').value = camera?.player || '';
  $('source').value = camera?.source || '';
  $('playerField').hidden = game === 'manual';
  $('editor').showModal();
  $('label').focus();
}

// Serialize changes so rapid edits always start with the latest saved profile.
let saving = Promise.resolve();
function change(update) {
  const task = saving.then(async () => {
    const next = structuredClone(config);
    update(next);
    config = await api.save(PovModel.settings(next));
    resetAuto();
    renderCameras();
  });
  saving = task.catch(() => {});
  return task;
}

async function remove(camera) {
  if (!window.confirm('Удалить камеру «' + camera.label + '»?')) return;
  const profile = game;
  await change(next => { next.profiles[profile] = next.profiles[profile].filter(row => row.id !== camera.id); });
  notice('Камера удалена.');
}

async function readInputs(endpoint) {
  const doc = new DOMParser().parseFromString(await api.inputs(endpoint), 'application/xml');
  if (doc.documentElement?.localName !== 'vmix') throw new Error('В ответе нет состояния vMix.');
  return [...doc.querySelectorAll('inputs > input')].map(input => ({
    key: input.getAttribute('key') || '',
    number: input.getAttribute('number') || '',
    title: input.getAttribute('title') || input.textContent
  }));
}

async function start() {
  config = await api.load();
  $('endpoint').value = config.endpoint;
  $('game').value = game;
  renderCameras();
  connect();
  listen($('game'), 'change', () => {
    game = $('game').value;
    notice('');
    renderCameras();
    connect();
  });
  listen($('auto'), 'change', () => {
    generation++;
    autoSource = '';
    if ($('auto').checked && !config.outputs[game].target) {
      resetAuto();
      throw new Error('Сохраните вход композиции и номер слоя.');
    }
    follow();
  });
  listen($('add'), 'click', () => edit());
  $('cancel').onclick = () => $('editor').close();
  $('outputForm').onsubmit = event => {
    event.preventDefault();
    const profile = game;
    const output = {target: $('target').value.trim(), layer: Number($('layer').value)};
    change(next => { next.outputs[profile] = output; }).then(() => notice('Слой POV сохранён.')).catch(showError);
  };
  $('connection').onsubmit = event => {
    event.preventDefault();
    const endpoint = $('endpoint').value.trim();
    change(next => { next.endpoint = endpoint; }).then(() => {
      $('endpoint').value = config.endpoint;
      $('mixState').textContent = 'Адрес сохранён.';
      setOptions('sources', []);
    }).catch(showError);
  };
  listen($('refresh'), 'click', async () => {
    const endpoint = config.endpoint;
    $('mixState').textContent = 'Загрузка входов…';
    try {
      const inputs = await readInputs(endpoint);
      if (config.endpoint !== endpoint) return;
      setOptions('sources', inputs.map(input => [input.key || input.number, input.number + ' · ' + input.title]));
      $('mixState').textContent = 'Входов vMix · ' + inputs.length;
    } catch (error) {
      $('mixState').textContent = 'Не удалось загрузить входы.';
      throw error;
    }
  });
  $('cameraForm').onsubmit = event => {
    event.preventDefault();
    const profile = game;
    const row = {
      id: editing || crypto.randomUUID(), label: $('label').value,
      player: game === 'manual' ? '' : $('player').value, source: $('source').value
    };
    const submit = $('cameraForm').querySelector('.primary');
    submit.disabled = true;
    change(next => {
      const rows = next.profiles[profile];
      const index = rows.findIndex(camera => camera.id === row.id);
      if (index >= 0) rows[index] = row;
      else rows.push(row);
    }).then(() => {
      $('editor').close();
      notice('Камера сохранена.');
    }).catch(error => {
      $('editorError').textContent = error.message;
    }).finally(() => { submit.disabled = false; });
  };
  $('editor').onclose = () => { $('editorError').textContent = ''; };
}
start().catch(showError);
