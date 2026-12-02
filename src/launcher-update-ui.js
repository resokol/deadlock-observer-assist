'use strict';
const launcherUpdate = (() => {
  const api = window.launcher;
  const text = document.getElementById('launcher-version');
  const button = document.getElementById('launcher-update-action');
  let action;
  let installed = '';
  let busy = false;
  async function check() {
    if (busy) return;
    button.hidden = true;
    try {
      installed = await api.update('version');
      const updated = await api.update('installed-update');
      if (updated) window.showTransfer({id:'launcher', title:'Constellation ' + updated, stage:'done'});
      text.textContent = 'Constellation ' + installed + ' · Проверка…';
      const result = await api.update('check');
      if (result.state === 'current' || result.state === 'ahead') {
        text.textContent = 'Constellation ' + installed + (result.state === 'ahead' ? ' · Новее опубликованной' : ' · Актуальная версия');
        return;
      }
      action = result.state === 'available' ? 'download' : 'login';
      text.textContent = 'Constellation ' + installed + (action === 'download' ? ' → ' + result.latest : ' · Для проверки нужен доступ к GitHub');
      button.textContent = action === 'download' ? 'Обновить лаунчер' : 'Войти в GitHub';
    } catch {
      text.textContent = 'Constellation ' + installed + ' · Не удалось проверить версию';
      action = 'releases';
      button.textContent = 'Открыть выпуски';
    }
    button.hidden = false;
  }
  button.onclick = async () => {
    if (busy) return;
    busy = button.disabled = true;
    try { await api.update(action); }
    catch (error) {window.showLauncherError(error);}
    finally { busy = button.disabled = false; }
  };
  api.onUpdateAccountClosed(check);
  return {check};
})();
