'use strict';

const canvas = document.getElementById('custom-minimap');
const context = canvas.getContext('2d');
const preview = new URLSearchParams(location.search).get('preview') === '1';
let palette;
let loading = false;
let previewPending = false;

async function draw() {
    if (loading) return;
    loading = true;
    try {
        const response = await fetch('/hud-minimap.png' + (preview ? '?preview=1' : ''), {
            cache: 'no-store', signal: AbortSignal.timeout(3500),
        });
        if (!response.ok) throw new Error('Minimap is unavailable');
        const bitmap = await createImageBitmap(await response.blob());
        if (canvas.width !== bitmap.width || canvas.height !== bitmap.height) {
            canvas.width = bitmap.width;
            canvas.height = bitmap.height;
        }
        context.clearRect(0, 0, canvas.width, canvas.height);
        context.drawImage(bitmap, 0, 0);
        bitmap.close();
        canvas.hidden = false;
    } catch {
        canvas.hidden = true;
    } finally {
        loading = false;
        if (!preview) setTimeout(draw, canvas.hidden ? 700 : 120);
        else if (previewPending) {
            previewPending = false;
            draw();
        }
    }
}

if (preview) {
    window.DeadlockHUD.subscribe(({ settings }) => {
        const next = JSON.stringify([settings?.leftColor, settings?.rightColor]);
        if (next === palette) return;
        palette = next;
        if (loading) previewPending = true;
        else draw();
    });
} else {
    draw();
}
