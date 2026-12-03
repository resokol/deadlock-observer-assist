'use strict';
// All broadcast graphics use the active HUD palette, including OBS sources.
window.DeadlockPalette = (() => {
    let names = {}, logos = {};
    return {
        apply(snapshot) {
            names = snapshot?.teamNames ?? {};
            logos = snapshot?.teamLogos ?? {};
            // Only the selected EMD profile changes the broadcast styling.
            const root = document.documentElement;
            const emd = snapshot?.hudPackage === 'battle-report-emd';
            if (emd && root.dataset.hudTheme !== 'emd') root.dataset.hudTheme = 'emd';
            else if (!emd && root.dataset.hudTheme === 'emd') delete root.dataset.hudTheme;
            for (const [key, property] of [['left', '--amber'], ['right', '--sapphire']]) {
                const color = snapshot?.teamColors?.[key];
                if (typeof color === 'string' && /^#[0-9a-f]{6}$/i.test(color))
                    document.documentElement.style.setProperty(property, color);
                else document.documentElement.style.removeProperty(property);
            }
        },
        name(side, fallback) { return names[String(side)] || fallback; },
        // Only tournament logos normalized and validated by the manager.
        logo(side) {
            const logo = logos[String(side)];
            if (typeof logo !== 'string' || logo.length > 1572886 ||
                !/^data:image\/png;base64,iVBORw0KGgo[A-Za-z0-9+/]*={0,2}$/.test(logo)) return null;
            const image = document.createElement('img');
            image.className = 'broadcast-team-logo';
            image.alt = '';
            image.setAttribute('aria-hidden', 'true');
            image.addEventListener('error', () => image.remove(), {once:true});
            image.src = logo;
            return image;
        }
    };
})();
