'use strict';
const launcherUpdate = (() => {
  const api = window.launcher;
  const text = document.getElementById('launcher-version');
  const button = document.getElementById('launcher-update-action');
  let action;
  let installed = '';
  async function check() {
    button.hidden = true;
    try {
      installed = await api.update('version');
      text.textContent = 'Constellation ' + installed + ' · Проверка…';
      const result = await api.update('check');
      if (result.state === 'current' || result.state === 'ahead') {
        text.textContent = 'Constellation ' + installed + (result.state === 'ahead' ? ' · Новее опубликованной' : ' · Актуальная версия');
        return;
      }
      action = result.state === 'available' ? 'download' : 'login';
      text.textContent = 'Constellation ' + installed + (action === 'download' ? ' → ' + result.latest : ' · Для проверки нужен доступ к GitHub');
      button.textContent = action === 'download' ? 'Скачать обновление' : 'Войти в GitHub';
    } catch {
      text.textContent = 'Constellation ' + installed + ' · Не удалось проверить версию';
      action = 'releases';
      button.textContent = 'Открыть выпуски';
    }
    button.hidden = false;
  }
  button.onclick = async () => {
    try { await api.update(action); }
    catch (error) {text.textContent = error.message;}
  };
  api.onUpdateAccountClosed(check);
  return {check};
})();
