'use strict';
// All broadcast graphics use the active HUD palette, including OBS sources.
window.DeadlockPalette = (() => {
    let names = {};
    return {
        apply(snapshot) {
            names = snapshot?.teamNames ?? {};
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
        name(side, fallback) { return names[String(side)] || fallback; }
    };
})();
