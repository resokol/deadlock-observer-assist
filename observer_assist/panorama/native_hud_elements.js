// Resolve stock panels without changing their layout or the data read by Panorama.
function doaNativeHudPanels(hud, minimap, options) {
    const show = [];
    const hide = [];
    if (!hud || !options) return {show, hide};

    const selectors = {
        minimap: ['minimap_persp'],
        topBar: ['TopBar'],
        health: ['health_and_abilities_container'],
        abilities: ['hud_signature'],
        items: ['hud_passive_items', 'ActiveAbilitiesMenu', 'ModsContainer'],
        passiveItems: ['hud_passive_items', 'ModsContainer'],
        activeItems: ['ActiveAbilitiesMenu'],
        stats: ['hudPlayerStats', 'hudActivePlayerStats', 'gold_and_ap_container', 'APContainer'],
        killFeed: ['DataFeed'],
        spectatorControls: ['spectate_bar'],
        announcements: ['CitadelHudGameAnnouncements'],
        chat: ['Chat'],
        objectiveHealth: ['objectives_health_friendly', 'objectives_health_enemy'],
    };
    for (const [key, ids] of Object.entries(selectors)) {
        const enabled = options.elements?.[key];
        if (typeof enabled !== 'boolean') continue;
        const targets = enabled ? show : hide;
        for (const id of ids) {
            if (key === 'items' && ((id === 'ActiveAbilitiesMenu' && typeof options.elements?.activeItems === 'boolean') ||
                (id !== 'ActiveAbilitiesMenu' && typeof options.elements?.passiveItems === 'boolean'))) continue;
            const panel = key === 'minimap' ? minimap : hud.FindChildTraverse(id);
            if (panel?.IsValid()) targets.push(panel);
        }
    }

    if (options.suppressRiftAnnouncement === true) {
        // Stock citadel_hud_game_announcements.xml creates GenericAnnouncement
        // under ToastManager. The opening title comes from the exact stock
        // citadel_main localization token, not a dedicated Rift-only CSS class.
        // Match that title only, including current game-language localization;
        // never hide the announcement container or other Rift outcomes.
        const announcements = hud.FindChildTraverse('CitadelHudGameAnnouncements');
        const toasts = announcements?.FindChildTraverse('ToastManager');
        const token = '#Citadel_HUD_Koth_Warning';
        const normalize = text => typeof text === 'string' ? text.trim().toLowerCase() : '';
        const titles = new Set([normalize(token), normalize('An Unstable Rift is Opening...')]);
        if (toasts?.IsValid()) {
            for (const toast of toasts.FindChildrenWithClassTraverse('GenericAnnouncement')) {
                const labels = toast.FindChildrenWithClassTraverse('AnnouncementTitle');
                if (labels.length !== 1 || !labels[0].IsValid()) continue;
                try {
                    const localized = normalize($.Localize(token, labels[0]));
                    if (localized) titles.add(localized);
                } catch (_) { /* Missing localization API: exact stock English/token only. */ }
                if (titles.has(normalize(labels[0].text))) hide.push(toast);
            }
        }
    }

    if (options.minimapBackground === false && minimap?.IsValid()) {
        const container = minimap.FindChildTraverse('minimap_container');
        const map = container?.FindChildTraverse('hud_minimap');
        for (const panel of [container?.FindChildTraverse('minimap_frame'), container?.FindChildTraverse('minimap_blur'),
                             map?.FindChildTraverse('map_render')]) {
            if (panel?.IsValid()) hide.push(panel);
        }
        // The same background wrapper also contains the UICanvas used for ziplines.
        // Hide only the stock map textures so lane paths and minimap markers stay visible.
        const background = map?.FindChildTraverse('MinimapBackgroundTest');
        if (background?.IsValid()) {
            for (let index = 0; index < background.GetChildCount(); index += 1) {
                const image = background.GetChild(index);
                if (image?.IsValid() && image.paneltype === 'Image' &&
                    ['backgroundImage1', 'backgroundImage2', 'backgroundImage3'].some(name => image.BHasClass(name))) {
                    hide.push(image);
                }
            }
        }
    }
    return {show, hide};
}
