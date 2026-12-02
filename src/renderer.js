const api = window.launcher;
const byId = id => document.getElementById(id);
const games = { deadlock: 'Deadlock', cs2: 'CS2', dota2: 'Dota 2', universal: 'Все игры' };
const profiles = [
  { tool: 'HUD', title: 'HUD Manager', description: 'Экранная графика матча', games: ['deadlock', 'cs2', 'dota2'] },
  { tool: 'Stat', title: 'Stat Manager', description: 'Статистика матча', games: ['cs2', 'dota2'] },
  { tool: 'POV', title: 'POV Manager', description: 'Универсальный профиль камеры', games: ['universal'] }
];
const tabs = { all: 'Библиотека', installed: 'Установленные', updates: 'Обновления' };
const pending = new Set();
const progress = new Map();
const progressNodes = new Map();
let apps = [];
let tab = 'all';

function element(tag, text = '', className = '') {
  const node = document.createElement(tag);
  node.textContent = text;
  if (className) node.className = className;
  return node;
}

function button(label, handler, className) {
  const node = element('button', label, className);
  node.type = 'button';
  node.addEventListener('click', handler);
  return node;
}

function message(error) {
  return error?.message || String(error);
}

function showLauncherError(error) {
  const dialog = byId('launcher-error');
  const body = byId('launcher-error-message');
  const detail = message(error);
  if (dialog.open) {
    if (!body.textContent.split('\n\n').includes(detail)) body.textContent += '\n\n' + detail;
  } else {
    body.textContent = detail;
    dialog.showModal();
  }
}

async function load() {
  apps = await api.list();
  render();
}

async function openWorkspace(tool, game, trigger) {
  trigger.disabled = true;
  try {
    await api.workspace(tool, game);
  } catch (error) {
    showLauncherError(error);
  } finally {
    trigger.disabled = false;
  }
}

function renderProfiles(query) {
  const container = byId('modes');
  container.replaceChildren();
  byId('profiles').hidden = tab !== 'all';
  if (tab !== 'all') return;

  for (const profile of profiles) {
    const matches = profile.games.filter(game =>
      [profile.title, profile.description, games[game], game, game === 'cs2' ? 'Counter-Strike 2' : '']
        .join(' ').toLowerCase().includes(query)
    );
    if (!matches.length) continue;
    const card = element('article', '', 'profile');
    const actions = element('div', '', 'actions');
    card.append(element('h3', profile.title), element('p', profile.description), actions);
    for (const game of matches) {
      const start = button(game === 'universal' ? 'Открыть' : games[game],
        event => openWorkspace(profile.tool, game, event.currentTarget), 'primary');
      start.setAttribute('aria-label', 'Открыть ' + profile.title + ' · ' + games[game]);
      actions.append(start);
    }
    container.append(card);
  }
  if (!container.childElementCount) container.append(element('p', 'Профили не найдены.', 'empty'));
}

function hasUpdate(app) {
  return Boolean(app.installed && app.latest && app.latest !== app.installed);
}

function version(app) {
  if (hasUpdate(app)) return 'Установлено ' + app.installed + ' → доступно ' + app.latest;
  if (app.installed) return 'Установлено · ' + app.installed;
  const available = app.latest || app.fallbackVersion;
  return available ? 'Доступно · ' + available : 'Версия не определена';
}

async function appAction(app, operation, status) {
  if (pending.has(app.id)) return;
  pending.add(app.id);
  progress.set(app.id, status);
  render();
  try {
    await operation(app.id);
  } catch (error) {
    showLauncherError(app.name + ' — ' + message(error));
  } finally {
    pending.delete(app.id);
    if (progress.get(app.id) === status) progress.delete(app.id);
    try {
      await load();
    } catch (error) {
      render();
      showLauncherError(error);
    }
  }
}

function renderRelease(app) {
  const card = element('article', '', 'release');
  const info = element('div', '', 'release-info');
  info.append(element('h3', app.name), element('div', app.repo, 'meta'));
  if (app.description) info.append(element('div', app.description, 'meta'));
  info.append(element('div', version(app), 'version'));
  const actions = element('div', '', 'actions');
  if (app.installed) {
    actions.append(button('Запустить', () => appAction(app, api.launch, 'Запуск приложения…'), 'primary'));
  }
  if (!app.installed || hasUpdate(app)) {
    actions.append(button(app.installed ? 'Обновить' : 'Установить',
      () => appAction(app, api.install, 'Подготовка к установке…'), 'primary'));
  }
  actions.append(button('GitHub', () => appAction(app, api.openRepo, 'Открытие репозитория…')));
  if (app.installed) {
    actions.append(button('Удалить с ПК', () => {
      if (confirm('Удалить «' + app.name + '» с компьютера?')) {
        appAction(app, api.uninstall, 'Удаление приложения…');
      }
    }));
  }
  const remove = button('Убрать из библиотеки', () => {
    if (confirm('Убрать «' + app.name + '» из библиотеки? Файлы останутся на компьютере.')) {
      appAction(app, api.remove, 'Удаление из библиотеки…');
    }
  });
  if (!app.installed) actions.append(remove);
  for (const control of actions.children) control.disabled = pending.has(app.id);
  const notice = element('div', progress.get(app.id) || '', 'progress');
  progressNodes.set(app.id, notice);
  card.append(info, actions, notice);
  return card;
}

function render() {
  const query = byId('search').value.trim().toLowerCase();
  byId('heading').textContent = tabs[tab];
  renderProfiles(query);
  progressNodes.clear();
  const cards = byId('cards');
  cards.replaceChildren();
  for (const app of apps) {
    if (tab === 'updates' && !hasUpdate(app)) continue;
    if (tab === 'installed' && !app.installed) continue;
    if (!(app.name + ' ' + app.repo).toLowerCase().includes(query)) continue;
    cards.append(renderRelease(app));
  }
  if (!cards.childElementCount) {
    const empty = { all: 'В библиотеке пока нет приложений из GitHub.', installed: 'Установленных приложений пока нет.', updates: 'Доступных обновлений нет.' };
    cards.append(element('p', query ? 'Приложения не найдены.' : empty[tab], 'empty'));
  }
}

api.progress(({ id, message }) => {
  progress.set(id, message);
  const notice = progressNodes.get(id);
  if (notice) notice.textContent = message;
});

byId('search').addEventListener('input', render);
for (const control of document.querySelectorAll('nav button')) {
  control.addEventListener('click', () => {
    tab = control.dataset.tab;
    document.querySelector('nav [aria-current]')?.removeAttribute('aria-current');
    control.setAttribute('aria-current', 'page');
    render();
  });
}

const form = byId('form');
const modal = byId('modal');
byId('add').onclick = () => {
  modal.showModal();
};
byId('cancel').onclick = () => modal.close();
form.elements.type.onchange = () => { byId('python-entry').hidden = form.elements.type.value !== 'python'; };
form.onsubmit = async event => {
  event.preventDefault();
  const submit = form.querySelector('[type=submit]');
  submit.disabled = true;
  try {
    await api.add(Object.fromEntries(new FormData(form)));
    modal.close();
    form.reset();
    form.elements.type.onchange();
    await load();
  } catch (error) {
    showLauncherError(error);
  } finally {
    submit.disabled = false;
  }
};

async function refresh() {
  const trigger = byId('refresh');
  if (trigger.disabled) return;
  trigger.disabled = true;
  const selfCheck = launcherUpdate.check();
  const errors = [];
  byId('status').textContent = 'Проверка релизов GitHub…';
  try {
    for (const app of apps) {
      try {
        await api.refresh(app.id);
      } catch (error) {
        errors.push(app.name + ' — ' + message(error));
      }
    }
    await load();
  } catch (error) {
    errors.push(message(error));
  } finally {
    await selfCheck;
    trigger.disabled = false;
    byId('status').textContent = 'Проверка завершена.';
    if (errors.length) showLauncherError(errors.join('\n'));
  }
}

byId('refresh').onclick = refresh;
render();
load().then(refresh).catch(error => { showLauncherError(error); });
