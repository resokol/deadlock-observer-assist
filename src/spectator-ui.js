(() => {
  const panel = document.getElementById('spectator');
  const enable = document.getElementById('spectator-enable');
  const monitor = document.getElementById('spectator-monitor');
  const base = document.getElementById('spectator-base');
  const refresh = document.getElementById('spectator-refresh');
  const status = document.getElementById('spectator-status');
  const error = document.getElementById('spectator-error');
  const branding = document.getElementById('deadlock-branding');
  const slots = Array.from(panel.querySelectorAll('[data-slot]'));
  let current;
  let busy = false;
  let request = 0;
  let timer;
  let actionError = '';
  let monitorOptions = '';

  function draw() {
    const active = Boolean(current?.enabled);
    enable.textContent = active ? 'Выключить оверлей' : 'Включить оверлей';
    enable.setAttribute('aria-pressed', String(active));
    enable.disabled = monitor.disabled = busy || !current;
    base.checked = Boolean(current?.base);
    base.disabled = busy || !active;
    refresh.disabled = busy || !active;
    for (const slot of slots) {
      slot.disabled = busy || !active;
      slot.setAttribute('aria-pressed', String(active && Number(slot.dataset.slot) === current.activeSlot));
    }
    const selected = slots.find(slot => Number(slot.dataset.slot) === current?.activeSlot);
    const description = active
      ? 'Оверлей включён. ' + (selected ? 'На экране — ' + selected.firstChild.textContent.trim() + '.' : 'Все панели скрыты.')
      : 'Оверлей выключен. Для управления панелями включите оверлей.';
    if (current && status.textContent !== description) status.textContent = description;
    const problem = [actionError, current?.error].filter(Boolean).join('\n');
    if (error.textContent !== problem) error.textContent = problem;
    if (!current) return;
    const displays = current.displays || [];
    const key = JSON.stringify(displays);
    if (key !== monitorOptions) {
      monitorOptions = key;
      monitor.replaceChildren(new Option('Основной монитор', 'primary'));
      for (const display of displays) {
        if (String(display.id) !== 'primary') monitor.add(new Option(display.label, String(display.id)));
      }
    }
    monitor.value = String(current.displayId ?? 'primary');
  }

  async function synchronize(action = 'status', value) {
    if (busy) return;
    const revision = ++request;
    const changing = action !== 'status';
    if (changing) {
      actionError = '';
      busy = true;
      draw();
    }
    try {
      const result = await window.launcher.spectator(action, value);
      if (revision !== request) return;
      current = result;
      if (!changing && !current?.error && status.dataset.failed) actionError = '';
      delete status.dataset.failed;
    } catch (reason) {
      if (revision !== request) return;
      actionError = reason.message || String(reason);
      if (!changing) {
        status.dataset.failed = 'true';
        current = undefined;
        status.textContent = 'Состояние оверлея недоступно.';
      }
    } finally {
      if (revision === request) {
        busy = false;
        draw();
      }
    }
  }

  enable.onclick = () => synchronize(current?.enabled ? 'disable' : 'enable', monitor.value);
  monitor.onchange = () => synchronize('monitor', monitor.value);
  for (const slot of slots) slot.onclick = () => synchronize('toggle', Number(slot.dataset.slot));
  base.onchange = () => synchronize('base', base.checked);
  refresh.onclick = () => synchronize('refresh');
  branding.onclick = async () => {
    branding.disabled = true;
    try {
      await window.launcher.deadlockBranding();
    } catch (reason) {
      actionError = reason.message || String(reason);
      draw();
    } finally {
      branding.disabled = false;
    }
  };
  window.spectatorPanel = {
    setVisible(visible) {
      if (visible === !panel.hidden) return;
      panel.hidden = !visible;
      clearInterval(timer);
      if (visible) {
        synchronize();
        timer = setInterval(() => { if (!document.hidden) synchronize(); }, 1200);
      }
    }
  };
})();
