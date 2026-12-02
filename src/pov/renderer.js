'use strict';

const $ = id => document.getElementById(id);
const query = new URLSearchParams(location.search);
const api = window.pov;
let config;
let game = PovModel.games.includes(query.get('game')) ? query.get('game') : 'manual';
let stream;
let connectionGeneration = 0;
let deadlockTimer;
let state = {};
let editing;
let editorSession = 0;
let editPhoto = '';
let pendingPhoto;
let photoGeneration = 0;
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
    detail.textContent = (camera.photoOnly || !camera.source ? 'Фото игрока' : 'vMix · ' + camera.source + (camera.photo || camera.photoInput ? ' · Фото в резерве' : '')) + (camera.player ? '  /  ID ' + camera.player : '');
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
      if (action === 'SetLayer' && !output.target) throw new Error('Сохраните вход композиции и номер слоя.');
      if (action === 'SetLayer' || camera.photo || camera.photoInput || camera.photoOnly) {
        let inputs = await readInputs(endpoint);
        if (!current()) return;
        let plan = PovModel.imagePlan(inputs, camera, endpoint);
        if (plan.importPhoto) {
          await api.addPhoto(endpoint, plan.importPhoto);
          for (let attempt = 0; attempt < 8 && plan.importPhoto; attempt++) {
            if (attempt) await new Promise(resolve => setTimeout(resolve, 200));
            if (!current()) return;
            inputs = await readInputs(endpoint);
            plan = PovModel.imagePlan(inputs, camera, endpoint);
          }
          if (plan.importPhoto) throw new Error('vMix ещё не подтвердил вход Image. Обновите список входов.');
        }
        if (!current()) return;
        if (action === 'SetLayer') {
          const assignment = PovModel.layerAssignment(inputs, output, {source: plan.input.key});
          await api.switch(endpoint, action, assignment.source, assignment);
        } else {
          await api.switch(endpoint, action, plan.input.key);
        }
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
  const camera = PovModel.matchCamera(config.profiles[game], state.focusId, state.focusAliases);
  if (!camera) {
    autoSource = '';
    switchNumber++;
    return;
  }
  if (camera.id === autoSource) return;
  autoSource = camera.id;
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

async function pollDeadlock(connection) {
  if (connection !== connectionGeneration) return;
  let delay = 450;
  try {
    const next = await api.deadlock();
    if (connection !== connectionGeneration) return;
    $('auto').disabled = false;
    $('feedState').textContent = next.live ? 'Подключено к HUD Manager Deadlock.' : 'HUD Manager ожидает состав матча.';
    acceptState(next);
  } catch {
    if (connection !== connectionGeneration) return;
    delay = 2000;
    resetAuto();
    $('auto').disabled = true;
    acceptState({});
    $('feedState').textContent = 'Запустите HUD Manager Deadlock на этом ПК. Поиск подключения…';
  }
  deadlockTimer = setTimeout(() => pollDeadlock(connection), delay);
}

function connect() {
  const connection = ++connectionGeneration;
  clearTimeout(deadlockTimer);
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
  if (game === 'deadlock') {
    $('feedState').textContent = 'Подключение к HUD Manager Deadlock…';
    pollDeadlock(connection);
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
  const session = ++editorSession;
  editing = camera?.id || null;
  pendingPhoto = null;
  editPhoto = camera?.photo || '';
  $('photoFile').value = '';
  $('photoOnly').checked = !!camera?.photoOnly;
  $('photoInput').value = camera?.photoInput || '';
  $('photoInfo').hidden = !editPhoto;
  $('photoPreview').removeAttribute('src');
  if (editPhoto) {
    const id = editPhoto;
    api.previewPhoto(id).then(data => {
      if (session === editorSession && editPhoto === id && !pendingPhoto) $('photoPreview').src = data;
    }).catch(error => { if (session === editorSession) $('editorError').textContent = error.message; });
  }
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
    shortTitle: input.getAttribute('shortTitle') || '',
    title: input.getAttribute('title') || input.textContent
  }));
}

async function preparePhoto(file) {
  if (!['image/png', 'image/jpeg', 'image/webp'].includes(file.type) || file.size > 24 * 1024 * 1024) {
    throw new Error('Выберите PNG, JPEG или WebP до 24 МБ.');
  }
  const bitmap = await createImageBitmap(file);
  const scale = Math.min(1, 1600 / Math.max(bitmap.width, bitmap.height));
  const canvas = document.createElement('canvas');
  canvas.width = Math.max(1, Math.round(bitmap.width * scale));
  canvas.height = Math.max(1, Math.round(bitmap.height * scale));
  canvas.getContext('2d').drawImage(bitmap, 0, 0, canvas.width, canvas.height);
  bitmap.close();
  const png = await new Promise(resolve => canvas.toBlob(resolve, 'image/png'));
  if (!png) throw new Error('Не удалось прочитать изображение.');
  return {bytes: new Uint8Array(await png.arrayBuffer()), preview: canvas.toDataURL('image/png')};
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
  $('clearPhoto').onclick = () => {
    photoGeneration++;
    pendingPhoto = null;
    editPhoto = '';
    $('photoFile').value = '';
    $('photoInfo').hidden = true;
    $('photoPreview').removeAttribute('src');
    $('cameraForm').querySelector('.primary').disabled = false;
  };
  $('photoFile').onchange = async () => {
    const file = $('photoFile').files[0];
    if (!file) return;
    const generation = ++photoGeneration;
    const session = editorSession;
    const active = () => generation === photoGeneration && session === editorSession;
    const submit = $('cameraForm').querySelector('.primary');
    submit.disabled = true;
    try {
      const photo = await preparePhoto(file);
      if (!active()) return;
      pendingPhoto = photo.bytes;
      $('photoPreview').src = photo.preview;
      $('photoInfo').hidden = false;
      $('editorError').textContent = '';
    } catch (error) {
      if (active()) $('editorError').textContent = error.message;
    } finally { if (active()) submit.disabled = false; }
  };
  $('cameraForm').onsubmit = async event => {
    event.preventDefault();
    const profile = game;
    const row = {
      id: editing || crypto.randomUUID(), label: $('label').value,
      player: game === 'manual' ? '' : $('player').value, source: $('source').value,
      photoOnly: $('photoOnly').checked, photoInput: $('photoInput').value, photo: editPhoto
    };
    const submit = $('cameraForm').querySelector('.primary');
    submit.disabled = true;
    try {
      if (pendingPhoto) row.photo = await api.storePhoto(pendingPhoto);
      await change(next => {
        const rows = next.profiles[profile];
        const index = rows.findIndex(camera => camera.id === row.id);
        if (index >= 0) rows[index] = row;
        else rows.push(row);
      });
      $('editor').close();
      notice('Камера сохранена.');
    } catch (error) {
      $('editorError').textContent = error.message;
    } finally { submit.disabled = false; }
  };
  $('editor').onclose = () => {
    editorSession++;
    pendingPhoto = null;
    $('editorError').textContent = '';
    $('cameraForm').querySelector('.primary').disabled = false;
  };
}
start().catch(showError);
