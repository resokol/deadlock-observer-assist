'use strict';

const query = new URLSearchParams(location.search);
const nativeHUD = query.get('hud');
if (nativeHUD) document.querySelector('iframe').src = nativeHUD;

const origin = query.get('service');
const logos = document.querySelectorAll('.logos img');
async function updateLogos() {
  try {
    const response = await fetch(origin + '/branding/deadlock', {cache:'no-store', signal:AbortSignal.timeout(2500)});
    if (!response.ok) throw Error();
    const {sides} = await response.json();
    logos.forEach((img, i) => {
      const team = sides[i];
      img.hidden = !team?.logoPath;
      if (img.hidden) { img.removeAttribute('src'); return; }
      const url = new URL(team.logoPath, origin).href;
      if (img.src !== url) img.src = url;
      img.alt = team.name;
    });
  } catch {
    // Preserve the last confirmed assignment during a brief receiver interruption.
  } finally { setTimeout(updateLogos, 1500); }
}
updateLogos();
