// The external profile may take precedence over the temporary HUD package.
// Only the full-mode package supplies this private layout and configured script.
function doaLoadExternalSession() {
    const root = $.GetContextPanel();
    if (!root || typeof $.CreatePanel !== 'function') return false;
    let loader;
    try {
        loader = $.CreatePanel('Panel', root, 'DhmExternalLoader');
        loader.visible = false;
        loader.hittest = false;
        if (loader.BLoadLayout('file://{resources}/layout/dhm_external_session.xml', false, false)) return true;
    } catch (_) {
        // The data-only profile is sufficient when the optional resource is absent.
    }
    loader?.DeleteAsync?.(0);
    return false;
}
