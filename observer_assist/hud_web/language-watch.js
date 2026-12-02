'use strict';

(() => {
    // The active frame host also drives its embedded package page.
    if (window.parent !== window || location.pathname === '/hud-editor/') return;
    async function check() {
        try {
            const response = await fetch('/hud-language.json', {cache: 'no-store', signal: AbortSignal.timeout(2500)});
            if (response.ok && (await response.json()).language !== document.documentElement.lang) {
                location.reload();
                return;
            }
        } catch { /* Retry after a receiver restart. */ }
        setTimeout(check, 2000);
    }
    setTimeout(check, 2000);
})();
