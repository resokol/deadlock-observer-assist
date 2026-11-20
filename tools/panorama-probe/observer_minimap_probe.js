(function () {
  'use strict';

  const context = $.GetContextPanel();
  const prefix = '[ObserverMinimapProbe] ';
  const positionPattern = /^\s*(-?\d+(?:\.\d+)?)%\s+(-?\d+(?:\.\d+)?)%(?:\s+-?\d+(?:\.\d+)?%)?\s*$/;
  let attempts = 0;
  let samples = 0;
  let lastState = null;

  function log(snapshot) {
    if (snapshot.state !== 'sample' && snapshot.state === lastState) return;
    lastState = snapshot.state;
    $.Msg(prefix + JSON.stringify(snapshot));
  }

  function findLayout() {
    let minimap = null;
    for (let parent = context; parent; parent = parent.GetParent()) {
      if (parent.id === 'hud_minimap') minimap = parent;
      if (parent.id === 'Hud') {
        return { hud: parent, minimap: minimap || parent.FindChildTraverse('hud_minimap') };
      }
    }
    return {};
  }

  function readMarkers(markers) {
    const players = [];
    const positionUnavailable = [];
    for (let slot = 0; slot < markers.length; slot++) {
      const marker = markers[slot];
      if (!marker.BHasClass('active') || marker.BHasClass('PlayerDead') || marker.visible === false) continue;
      if (typeof marker.IsVisible === 'function' && !marker.IsVisible()) continue;

      const team1 = marker.BHasClass('team1');
      if (team1 === marker.BHasClass('team2')) continue;
      const team = team1 ? 1 : 2;
      const match = positionPattern.exec(marker.style?.position ?? '');
      if (match) {
        const [x, y] = [Number(match[1]) / 100, Number(match[2]) / 100];
        if (x >= 0 && x <= 1 && y >= 0 && y <= 1) players.push({ slot, team, x, y });
      } else {
        const offsetX = marker.actualxoffset;
        const offsetY = marker.actualyoffset;
        positionUnavailable.push({
          slot, team,
          offsetX: Number.isFinite(offsetX) ? offsetX : null,
          offsetY: Number.isFinite(offsetY) ? offsetY : null,
        });
      }
    }
    log({ state: 'sample', time: Date.now(), players, positionUnavailable });
  }

  function poll() {
    if (!context || (typeof context.IsValid === 'function' && !context.IsValid())) return;
    attempts++;
    try {
      const { hud, minimap } = findLayout();
      if (!hud || !minimap) {
        log({ state: 'waiting_for_minimap' });
      } else if (!hud.BHasClass('spec_mode')) {
        log({ state: 'waiting_for_observer' });
      } else if (minimap.visible === false || (typeof minimap.IsVisible === 'function' && !minimap.IsVisible())) {
        log({ state: 'waiting_for_visible_minimap' });
      } else {
        const markers = minimap.Children().filter(panel => panel.BHasClass('player') && panel.BHasClass('map_button'));
        if (markers.some(panel => panel.BHasClass('localplayer'))) {
          log({ state: 'waiting_for_observer' });
        } else if (markers.length) {
          readMarkers(markers);
          samples++;
        } else {
          log({ state: 'waiting_for_markers' });
        }
      }
    } catch (error) {
      log({ state: 'api_error', message: String(error) });
      return;
    }
    if (attempts < 1200 && samples < 40) $.Schedule(0.5, poll);
    else log({ state: 'finished', samples });
  }

  poll();
})();
