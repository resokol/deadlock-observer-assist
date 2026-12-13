const nativeHudOptions = null;
(function () {
    const root = $.GetContextPanel();
    let previousPlayer = '';
    let previousHud = null;
    let selectedPlayer = '';
    let selectedSide = null;
    let selectedDetails = {};
    let selection = 0;
    $.Msg('[DOA-PANORAMA] sampler loaded');
    const wantsMinimapOnly = false;
    const hidden = new Map();
    let appliedMap = null;
    let appliedPause = null;
    let appliedCrosshair = null;
    let nextHudRefresh = 0;
    let lastRoster = 0;
    let bossCountdown = null;
    let bossAvailable = false;
    let bossSpawnedAt = null;
    let bossAvailableMap = null;
    let matchEnded = false;
    let matchWinner = null;
    // MatchEnd/TopBar may survive a host transition on Valve's reused HUD.
    // Assign every native packet to the sampler's own match lifecycle.
    let matchIdentity = null;
    let matchLifecycle = 0;
    let identityPending = false;
    let blockedIdentity = null;
    let terminalClock = null;
    let restartCandidate = null;
    let lastEndPacket = 0;
    let lastNativeIdentity = null;
    let nextIdentityLookup = 0;
    let debugMatchLabel = null;
    function nativeIdentity(now) {
        // The debug label lives in the sibling HudAndDbOverlay layout.
        // Search its common ancestors sparingly, never the tree every 25ms.
        if (now < nextIdentityLookup) return lastNativeIdentity;
        nextIdentityLookup = now + 250;
        if (!validPanel(debugMatchLabel)) {
            debugMatchLabel = null;
            for (let panel = root, depth = 0; validPanel(panel) && depth < 12;
                    panel = panel.GetParent?.(), depth += 1) {
                const candidate = panel.FindChildTraverse?.('ClientServerDebugStats');
                if (candidate && typeof candidate.text === 'string') {
                    debugMatchLabel = candidate;
                    break;
                }
            }
        }
        const ids = debugMatchLabel && typeof debugMatchLabel.text === 'string' &&
            debugMatchLabel.text.match(/\b[1-9][0-9]{7,19}\b/g);
        if (ids && ids.length === 1) {
            lastNativeIdentity = ids[0];
        } else {
            // The overlay's metadata sampler also writes the same exact ID
            // on the common root. The two layouts may not expose each other
            // directly in a particular game build.
            let common=root;
            for (let i=0; i<12 && validPanel(common.GetParent?.()); i++) common=common.GetParent();
            const shared=common.GetAttributeString?.('doa_match_id','');
            lastNativeIdentity = typeof shared==='string' && /^[1-9][0-9]{7,19}$/.test(shared) ? shared : null;
        }
        return lastNativeIdentity;
    }
    let matchMap = null;
    let matchHud = null;
    let minimapGeneration = 0;
    let terminalMapUntil = null;
    let terminalMapTriggered = false;
    let lastMapBases = {};
    let lastMapClock = null;
    let verifiedMinimap = null;
    let lastMinimapState = '';
    let lastMinimapStateAt = 0;
    const terminalMapStyles = new Map();
    let lastFrame = 0;
    let lastFrameKey = '';
    let sequence = 0;
    const session = Date.now().toString(36) + '-' + Math.random().toString(36).slice(2, 10);
    let rift = null;
    let riftMap = null;
    let riftSequence = 0;
    let riftWatching = false;
    let riftWarningDeadline = null;
    let hiddenRiftWarning = null;
    let savedRiftWarningStyle = null;
    let nextRiftCheck = 0;
    let lastRiftPacket = 0;
    let midBoss = null;
    let dataFeed = null;
    let bossSequence = 0;
    let claimSequence = 0;
    let nextBossCheck = 0;
    let lastBossPacket = 0;
    let bossFeedEntries = new Map();
    let nativeFeed = null;
    let nativeFeedHud = null;
    let nativeFeedClock = null;
    let nativeFeedRows = new Map();
    let nativeFeedSequence = 0;
    let nativeFeedEvents = [];
    let urnCarry = null;
    let activeUrnCarrier = null;
    let lastCarrierClock = null;
    const readUrnCarrier = typeof doaUrnCarrierReader === 'function' && doaUrnCarrierReader();
    let nextFeedCheck = 0;
    let nextCarrierCheck = 0;
    let lastFeedPacket = 0;
    const spentRejuvenators = {2: new Map(), 3: new Map()};
    const spentBadgeLifetime = 8000;
    let reportedError = false;
    let reportedRestoreError = false;
    const sampleInterval = 0.025;

    function restorePanelOpacity(panel, opacity) {
        try {
            if (!panel.IsValid()) return;
            if (!opacity && typeof panel.ClearPropertyFromCode === 'function') {
                panel.ClearPropertyFromCode('opacity');
            } else {
                panel.style.opacity = opacity || '1.0';
            }
        } catch (error) {
            if (!reportedRestoreError) {
                reportedRestoreError = true;
                $.Msg('[DOA-PANORAMA] opacity restore diagnostic: ' + String(error));
            }
        }
    }

    const nativeObjectiveStyles = new Map();
    let nativeObjectivesVisible = false;

    function restoreObjectiveStyles(active = new Map()) {
        for (const [panel, saved] of nativeObjectiveStyles) {
            for (const [property, original] of saved) {
                if (active.get(panel)?.has(property)) continue;
                try {
                    if (validPanel(panel)) {
                        if (!original && typeof panel.ClearPropertyFromCode === 'function') {
                            panel.ClearPropertyFromCode(property.replace(/[A-Z]/g, letter => '-' + letter.toLowerCase()));
                        } else panel.style[property] = original;
                    }
                } catch (_) { /* Reconnect can destroy a panel while restoring it. */ }
                saved.delete(property);
            }
            if (!saved.size) nativeObjectiveStyles.delete(panel);
        }
    }

    // Valve's current TopBar already owns this live widget. Its own stylesheet
    // collapses both the widget and the LiveGame ObjectiveCtn. Reveal only
    // those exact panels; never build a second copy of game assets.
    function updateNativeObjectives(minimap, hud) {
        const top = activeTopBar(minimap, hud);
        const map = wantsMinimapOnly && nativeHudOptions?.nativeObjectives === true && isSpectating(minimap)
            ? top?.FindChildTraverse('ObjectivesMap') : null;
        const containers = validPanel(map) && map.paneltype === 'CitadelObjectivesMap'
            ? map.FindChildrenWithClassTraverse('ObjectiveCtn') : [];
        const container = containers.length === 1 ? containers[0] : null;
        const active = new Map();
        nativeObjectivesVisible = false;
        if (validPanel(container) && Boolean(hasAncestorClass(map, 'ThreeLane')) !== Boolean(hasAncestorClass(map, 'FourLane')) &&
                !hasAncestorClass(map, 'GameStatePreGame') && !hasAncestorClass(map, 'GameStatePreGameWait') &&
                !hasAncestorClass(map, 'gStreetBrawl') && structureRows(top, true)) {
            const set = (panel, property, value) => {
                if (!nativeObjectiveStyles.has(panel)) nativeObjectiveStyles.set(panel, new Map());
                if (!nativeObjectiveStyles.get(panel).has(property))
                    nativeObjectiveStyles.get(panel).set(property, panel.style[property] || '');
                if (!active.has(panel)) active.set(panel, new Set());
                active.get(panel).add(property);
                panel.style[property] = value;
            };
            set(map, 'visibility', 'visible');
            set(map, 'marginTop', '100px');
            set(container, 'visibility', 'visible');
            const colors = nativeHudOptions.minimapTeamColors;
            if (colors) for (const icon of container.FindChildrenWithClassTraverse('Icon')) {
                const team1 = icon.BHasClass('Team1'), team2 = icon.BHasClass('Team2');
                if (validPanel(icon) && team1 !== team2 && icon.BHasClass('Alive')) {
                    set(icon, 'backgroundColor', colors[team1 ? 'left' : 'right']);
                }
            }
            nativeObjectivesVisible = true;
        }
        restoreObjectiveStyles(active);
        return nativeObjectivesVisible ? map : null;
    }

    function restoreHud() {
        restoreObjectiveStyles();
        nativeObjectivesVisible = false;
        const wasHidden = hidden.size > 0;
        for (const [panel, opacity] of hidden) {
            restorePanelOpacity(panel, opacity);
        }
        hidden.clear();
        appliedMap = null;
        appliedPause = null;
        appliedCrosshair = null;
        if (wasHidden) $.Msg('[DOA-PANORAMA] HUD restored');
    }

    // These are siblings of HudCore in Valve's hud.xml. Escape and Settings
    // change their visibility through stock CSS and native input handlers.
    const menuLayers = new Map([
        ['EscapeMenu', 'CitadelHudEscapeMenu'],
        ['PopupManager', 'PopupManager'],
        ['ContextMenuManager', 'CitadelContextMenuManager'],
        ['TooltipManager', 'CitadelTooltipManager'],
    ]);

    function updateHud(minimap, observing, now) {
        if (!observing || (!wantsMinimapOnly && !nativeHudOptions) || !minimap) {
            if (appliedMap || hidden.size) restoreHud();
            return;
        }
        // PregameCountdown has another PausedGameContainer before the actual match pause.
        const pause = appliedPause?.IsValid() ? appliedPause :
            root.FindChildTraverse('PausedInfo')?.FindChildTraverse('PausedGameContainer') ?? null;
        // The stock reticle contains weapon/hero-specific children. Preserve its branch
        // and let the native view_is_in_eye rules decide when those children appear.
        const hud = activeHud(minimap);
        const crosshair = wantsMinimapOnly ? hud.FindChildTraverse('crosshair') : null;
        const samePanels = appliedMap === minimap && appliedPause === pause && appliedCrosshair === crosshair;
        if (samePanels && updateHud.selection === selection && now < nextHudRefresh) return;
        updateHud.selection = selection;
        nextHudRefresh = now + 200;
        // A previous spectator's crosshair may still be attached. Keep the
        // whole live branch even while its hero-specific children are loading.
        // Never set opacity/visibility on the game's own sight geometry.
        const scopes = new Set();
        if (wantsMinimapOnly || nativeHudOptions?.elements?.showCrosshair === false) {
            const first = crosshair || hud.FindChildTraverse('crosshair');
            if (validPanel(first)) scopes.add(first);
            for (const gameplay of hud.FindChildrenWithClassTraverse?.('gameplay_hud') || []) {
                const sight = gameplay?.FindChildTraverse('gameplay_hud_alive')?.FindChildTraverse('crosshair');
                if (validPanel(sight)) scopes.add(sight);
            }
            for (const gun of hud.FindChildrenWithClassTraverse?.('ability_element_gun') || []) {
                if (!validPanel(gun)) continue;
                let scope = gun;
                for (let owner = gun.GetParent(); validPanel(owner) && owner !== hud; owner = owner.GetParent()) {
                    if (owner.id !== 'crosshair' && owner.paneltype !== 'Citadel_AbilityHUDPanels') continue;
                    scope = owner;
                    break;
                }
                scopes.add(scope);
            }
        }
        const {show, hide} = nativeHudOptions ? doaNativeHudPanels(hud, minimap, nativeHudOptions, scopes)
            : {show: [], hide: []};
        if (wantsMinimapOnly) for (const scope of scopes) {
            if (scope !== crosshair && !show.includes(scope)) show.push(scope);
        }
        // Opacity suppression preserves progress readings for custom meters.
        // Keep both native branches when the operator disables custom HP.
        const nativeHealth = ['objectives_health_friendly', 'objectives_health_enemy']
            .map(id => hud.FindChildTraverse(id))
            .filter(validPanel);
        // A live renderer may attach under another layout while the previous
        // minimap_persp is still valid. Hiding that renderer's parent makes the
        // entire map disappear, even though its own opacity is untouched.
        const maps = new Set([minimap]);
        if (wantsMinimapOnly && nativeHudOptions?.elements?.minimap !== false) {
            for (const renderer of hud.FindChildrenWithClassTraverse?.('HudMinimap') || []) {
                for (let node = renderer; validPanel(node) && node !== hud; node = node.GetParent()) {
                    if (node.id === 'minimap_persp') {
                        maps.add(node);
                        break;
                    }
                }
            }
        }
        const damageImpact = hud.FindChildTraverse('damage_impact');
        const criticalPanels=[];
        // Stock damage impact has a real native Critical label. Retain
        // only that label; KILL/ASSIST, portrait, bounty and HP badge remain hidden.
        if (wantsMinimapOnly && validPanel(damageImpact) && damageImpact.paneltype === 'CitadelDamageImpact') {
            for (const row of damageImpact.FindChildrenWithClassTraverse?.('damageImpactInstance') || []) {
                if(!validPanel(row))continue;
                if(row.BHasClass('Critical')&&!row.BHasClass('killed')&&!row.BHasClass('assist')) {
                    for(const label of row.FindChildrenWithClassTraverse('criticalLabel')) {
                        if(validPanel(label)&&label.paneltype==='Label') criticalPanels.push(label);
                    }
                } else hide.push(row);
            }
            if (!criticalPanels.length) hide.push(damageImpact);
        }
        const nativeObjectives = updateNativeObjectives(minimap, hud);
        const desired = new Set(hide);
        const keep = new Set();
        const parents = new Set();
        for (const target of wantsMinimapOnly ? [...maps, pause, crosshair, nativeObjectives, ...criticalPanels, ...show] : []) {
            if (!target) continue;
            const path = [];
            let node = target;
            for (let i = 0; node && node !== hud && i < 32; i += 1) {
                path.push(node);
                node = node.GetParent();
            }
            if (node !== hud) {
                if (target === minimap) {
                    restoreHud();
                    return;
                }
                continue;
            }
            for (const child of path) {
                keep.add(child);
                parents.add(child.GetParent());
            }
        }
        // Keep the exact native objective branches, including any shared
        // parent hidden by another managed HUD section.
        // Explicit hidden sections can contain a permitted native child.
        // Restore the entire kept path, then suppress only its siblings.
        for(const panel of keep) desired.delete(panel);
        for (const parent of parents) {
            if (maps.has(parent) || parent === pause || parent === crosshair || parent === nativeObjectives || criticalPanels.includes(parent) || show.includes(parent)) continue;
            for (let index = 0; index < parent.GetChildCount(); index += 1) {
                const panel = parent.GetChild(index);
                if (!panel || !panel.IsValid() || keep.has(panel)) continue;
                if (menuLayers.has(panel.id) && menuLayers.get(panel.id) === panel.paneltype) continue;
                desired.add(panel);
            }
        }
        // Only suppress the original strip while the custom replacement owns it.
        if (wantsMinimapOnly && nativeHudOptions?.elements?.objectiveHealth !== true)
            for (const panel of nativeHealth) desired.add(panel);
        for (const [panel, opacity] of hidden) {
            if (!desired.has(panel) || !panel.IsValid()) {
                hidden.delete(panel);
                restorePanelOpacity(panel, opacity);
            }
        }
        for (const panel of desired) {
            if (!panel.IsValid() || hidden.has(panel)) continue;
            hidden.set(panel, panel.style.opacity || '');
            panel.style.opacity = '0.0';
        }
        appliedMap = minimap;
        appliedPause = pause;
        appliedCrosshair = crosshair;
        if (!samePanels && wantsMinimapOnly) {
            $.Msg('[DOA-PANORAMA] minimap-only applied; hidden=' + hidden.size + '; pause=' + keep.has(pause));
        }
    }

    function firstLabel(parent, className) {
        if (!parent || !parent.IsValid()) return null;
        const labels = parent.FindChildrenWithClassTraverse(className);
        return labels.length === 1 ? labels[0] : null;
    }

    function labelText(label) {
        if (!label || typeof label.text !== 'string') return null;
        const text = label.text.trim();
        return text && !/^\{[^}]+\}$/.test(text) ? text.slice(0, 160) : null;
    }

    function readNumber(label) {
        const text = (labelText(label) || '').replace(/[\s\u00a0\u202f]/g, '');
        if (!/^\/?\d{1,7}$/.test(text)) return null;
        return Number(text.replace('/', ''));
    }

    function soulText(label) {
        const text = (labelText(label) || '').replace(/<[^>]+>/g, '').trim();
        const compact = text.replace(/[\s\u00a0\u202f]/g, '');
        if (/^\d{1,3}(?:,\d{3})+$/.test(compact)) return compact.replace(/,/g, '');
        return /^(?:\d{1,9}|\d{1,6}(?:[.,]\d{1,3})?[kKmMкКмМ])$/.test(compact) ? text : null;
    }

    function soulLabel(parent, id) {
        return soulText(parent?.FindChildTraverse(id)) ?? soulText(firstLabel(parent, id));
    }

    function encode(value) {
        return JSON.stringify(value)
            .replace(/[^\x20-\x7e]/g, character => '\\u' + character.charCodeAt(0).toString(16).padStart(4, '0'));
    }

    function logJson(marker, value) {
        $.Msg(marker + encode(value));
    }

    function validPanel(panel) {
        return !!panel && panel.IsValid();
    }

    function isSpectating(minimap) {
        for (let panel = minimap; validPanel(panel); panel = panel.GetParent?.()) {
            if (panel.BHasClass?.('TeamSpectator')) return true;
        }
        return false;
    }

    function visibleMap(panel, requireRoot = false) {
        if (!validPanel(panel)) return false;
        for (; panel; panel = panel.GetParent?.()) {
            if (!validPanel(panel) || panel.visible === false) return false;
            if (panel === root) return true;
        }
        return !requireRoot;
    }

    let replacementMap = null;
    let nextMapSearch = 0;

    function activeMinimap(now) {
        const first = root.FindChildTraverse('minimap_persp');
        const firstVisible = visibleMap(first);
        // A replaced GlobalClassListener can retain visible=true while its layout
        // is empty. Prefer a rendered replacement, but keep a lone collapsed map
        // available for telemetry when the operator hides the minimap.
        const hasArea = panel => panel.actuallayoutwidth !== 0 && panel.actuallayoutheight !== 0;
        if (firstVisible && hasArea(first)) {
            replacementMap = null;
            return first;
        }
        // The old match tree may remain alive but hidden or invalid during reconnect.
        // Search only in this HUD and bound the work during transitions.
        if (visibleMap(replacementMap, true) && hasArea(replacementMap)) return replacementMap;
        if (!first || now < nextMapSearch) return firstVisible ? first : null;
        nextMapSearch = now + 200;
        replacementMap = null;
        const pending = [root];
        for (let count = 0; pending.length && count < 4096; count += 1) {
            const panel = pending.pop();
            if (!validPanel(panel) || panel.visible === false) continue;
            if (panel.id === 'minimap_persp' && hasArea(panel)) {
                replacementMap = panel;
                return panel;
            }
            for (let i = panel.GetChildCount() - 1; i >= 0; i -= 1) pending.push(panel.GetChild(i));
        }
        return firstVisible ? first : null;
    }

    function activeHud(minimap) {
        for (let panel = minimap; validPanel(panel); panel = panel.GetParent?.()) {
            if (panel.id === 'Hud') return panel;
        }
        return root.id === 'Hud' ? root : (root.FindChildTraverse('Hud') || root);
    }

    function activeTopBar(minimap, hud = activeHud(minimap)) {
        // The top bar is a sibling branch of the minimap in Valve's live Hud.
        // A previous HUD tree can survive reconnect, so do not pair its hidden
        // objective widget with the current match's minimap.
        for (let panel = minimap; validPanel(panel); panel = panel.GetParent?.()) {
            for (let i = 0; i < panel.GetChildCount?.(); i++) {
                const child = panel.GetChild(i);
                if (child?.id === 'TopBar' && visibleMap(child)) return child;
            }
            if (panel === hud) break;
        }
        const found = hud?.FindChildTraverse('TopBar');
        return typeof found?.IsValid === 'function' && visibleMap(found) ? found : null;
    }

    function minimapMarkerTeam(marker) {
        const team1 = marker.BHasClass('team1'), team2 = marker.BHasClass('team2');
        if (team1 || team2) return team1 === team2 ? null : (team1 ? 'left' : 'right');
        // Stock Panorama also uses friend/enemy instead of absolute team classes
        // when the observer changes POV. Only translate if the native HUD
        // exposes an unambiguous localPlayerTeam1/2 perspective.
        const friend = marker.BHasClass('friend'), enemy = marker.BHasClass('enemy');
        if (friend === enemy) return null;
        let local1 = false, local2 = false;
        for (let panel = marker; validPanel(panel); panel = panel.GetParent()) {
            local1 = local1 || panel.BHasClass('localPlayerTeam1');
            local2 = local2 || panel.BHasClass('localPlayerTeam2');
        }
        if (local1 === local2) return null;
        return friend === local1 ? 'left' : 'right';
    }

    const minimapStyles = new Map();
    let nextMinimapUpdate = 0;
    let hiddenMinimapFrame = null;
    let originalMinimapFrameOpacity = '';
    let terrainBackdrop = null;
    let hiddenMinimapLocation = null;
    let originalMinimapLocationOpacity = '';

    function updateMinimapBackdrop(frame, terrain) {
        if (hiddenMinimapFrame !== frame) {
            if (hiddenMinimapFrame) restorePanelOpacity(hiddenMinimapFrame, originalMinimapFrameOpacity);
            hiddenMinimapFrame = frame;
            if (frame) {
                originalMinimapFrameOpacity = frame.style.opacity || '';
            }
        }
        if (frame) frame.style.opacity = '0.0';
        if (terrainBackdrop?.IsValid() && terrainBackdrop.GetParent() !== terrain) {
            terrainBackdrop.DeleteAsync(0);
            terrainBackdrop = null;
        }
        if (terrain && !terrainBackdrop?.IsValid()) {
            terrainBackdrop = $.CreatePanel('Image', terrain, 'DhmMinimapBackdrop');
            terrainBackdrop.AddClass('can_zoom');
            terrainBackdrop.hittest = false;
            terrainBackdrop.hittestchildren = false;
            Object.assign(terrainBackdrop.style, {
                width: '100%', height: '100%', zIndex: '-4', opacity: '0.86',
            });
            // Native terrain layers change floors, but player markers still cover the full map.
            terrainBackdrop.SetImage('s2r://panorama/images/doa/minimap_surface.vsvg');
            $.Msg('[DOA-MINIMAP] terrain backdrop applied');
        }
    }

    function updateSpectatorMinimap(minimap, now) {
        if (now < nextMinimapUpdate) return;
        nextMinimapUpdate = now + 200;
        // The engine renders ziplines as a single canvas, without independently
        // addressable per-team paths. Native mode keeps native marker ownership
        // colors consistent with those same game-rendered paths. Broadcast
        // colors can still govern the separate overlay, world outlines and top bar.
        const colors = nativeHudOptions?.nativeMinimapColors === true ? null : nativeHudOptions?.minimapTeamColors;
        const container = validPanel(minimap) ? minimap.FindChildTraverse?.('minimap_container') : null;
        const location = validPanel(minimap) ? minimap.FindChildTraverse?.('minimap_location') : null;
        const spectating = (colors || container || location) && isSpectating(minimap);
        // The transparent-background option already hides the frame with the other HUD panels.
        const backdropEnabled = spectating && nativeHudOptions?.minimapBackground !== false &&
            nativeHudOptions?.customMinimapBackdrop !== false;
        const frame = backdropEnabled ? container?.FindChildTraverse('minimap_frame') : null;
        const terrain = backdropEnabled ? container?.FindChildTraverse('MinimapBackgroundTest') : null;
        updateMinimapBackdrop(frame?.IsValid() ? frame : null, terrain?.IsValid() ? terrain : null);
        const visibleLocation = spectating && location?.IsValid() ? location : null;
        if (visibleLocation !== hiddenMinimapLocation) {
            if (hiddenMinimapLocation) restorePanelOpacity(hiddenMinimapLocation, originalMinimapLocationOpacity);
            hiddenMinimapLocation = visibleLocation;
            if (visibleLocation) {
                originalMinimapLocationOpacity = visibleLocation.style.opacity || '';
                $.Msg('[DOA-MINIMAP] street label hidden');
            }
        }
        if (visibleLocation) visibleLocation.style.opacity = '0.0';
        const active = new Set();
        const hadMarkers = minimapStyles.size > 0;
        function tint(panel, property, color) {
            if (!panel?.IsValid()) return;
            if (!minimapStyles.has(panel)) minimapStyles.set(panel, {property, original: panel.style[property] || ''});
            active.add(panel);
            // The native panel can be reused with its rendering style reset while
            // the inline style getter still returns the previous override.
            panel.style[property] = color;
        }
        if (colors && spectating) {
            for (const marker of minimap.FindChildrenWithClassTraverse('map_button')) {
                if (!marker.IsValid()) continue;
                const team = minimapMarkerTeam(marker);
                if (!team) continue;
                const color = colors[team];
                if (marker.BHasClass('player')) tint(marker.FindChildTraverse('BackgroundImage'), 'backgroundColor', color);
                // Guardian/Walker icons carry actual team ownership. The stock zipline
                // canvas has no separately addressable team paths.
                if (wantsMinimapOnly && marker.BHasClass('boss') &&
                    (marker.BHasClass('boss_icon_t1') || marker.BHasClass('boss_icon_t2'))) {
                    // Friendly structures use native individual lane colors in POV.
                    if (marker.BHasClass('friend') && ['yellowLane', 'greenLane', 'blueLane', 'purpleLane'].some(lane => marker.BHasClass(lane))) continue;
                    for (const image of marker.FindChildrenWithClassTraverse('boss_image')) tint(image, 'washColor', color);
                }
            }
        }
        for (const [panel, {property, original}] of minimapStyles) {
            if (active.has(panel)) continue;
            try {
                if (panel.IsValid()) {
                    if (!original && typeof panel.ClearPropertyFromCode === 'function') panel.ClearPropertyFromCode(property === 'washColor' ? 'wash-color' : 'background-color');
                    else panel.style[property] = original;
                }
            } catch (error) {
                // A panel may be destroyed between validity check and style restore.
            }
            minimapStyles.delete(panel);
        }
        if (!hadMarkers && active.size) $.Msg('[DOA-MINIMAP] team colors applied: ' + active.size);
    }

    function riftPhase(minimap) {
        if (!isSpectating(minimap)) return null;
        let active = 0;
        let warning = 0;
        for (const point of minimap.FindChildrenWithClassTraverse('capture_point')) {
            if (!point.IsValid() || point.visible === false || !point.BHasClass('map_button')) continue;
            if (point.BHasClass('koth_warning')) warning += 1;
            else if (point.BHasClass('active')) active += 1;
        }
        if (active === 1) return 'spawned';
        return !active && warning === 1 ? 'warning' : null;
    }

    function feedActor(row, top) {
        const actor = row.FindChildTraverse('KillerContainer');
        if (!actor) return null;
        const name = labelText(firstLabel(actor, 'killerInfo'));
        const amber = actor.BHasClass('team_1');
        const sapphire = actor.BHasClass('team_2');
        const sideFromClass = amber !== sapphire ? (amber ? 2 : 3) : null;
        const matches = [];
        if (name) {
            for (const [side, relation] of [[2, 'Friendly'], [3, 'Enemy']]) {
                const cards = doaSpectatorCards(top.FindChildTraverse('Team' + relation));
                for (const card of cards) {
                    if (labelText(firstLabel(card, 'PlayerName')) === name) matches.push(side);
                }
            }
        }
        const exact = matches.length === 1 ? matches[0] : null;
        if (exact && sideFromClass && exact !== sideFromClass) return null;
        const side = sideFromClass ?? exact;
        return side ? { side, name, uniqueOnSide: matches.filter(match => match === side).length === 1 } : null;
    }

    function newMidBoss() {
        return { id: session + ':boss:' + ++bossSequence, killedBy: null, killedAt: null, claimedBy: null, claimedAt: null };
    }

    function publishMidBoss(now) {
        logTelemetry({ version: 1, kind: 'midboss', stream: session, midBoss });
        lastBossPacket = now;
    }

    function updateMidBoss(minimap, top, now) {
        if (now < nextBossCheck) return;
        nextBossCheck = now + 50;
        const feed = top && minimap?.IsValid() && isSpectating(minimap) ? activeHud(minimap).FindChildTraverse('DataFeed') : null;
        const sameFeed = !!feed && feed === dataFeed;
        let changed = !sameFeed && !!midBoss;
        if (!sameFeed) {
            dataFeed = feed;
            midBoss = null;
            bossFeedEntries.clear();
            for (const spent of Object.values(spentRejuvenators)) spent.clear();
        }
        if (feed?.IsValid()) {
            const currentEntries = new Map();
            for (const [className, event] of [['midBoss', 'killed'], ['isRejuvenatorPickup', 'claimed'], ['isRejuvenatorUsed', 'spent']]) {
                const fresh = [];
                for (const row of feed.FindChildrenWithClassTraverse(className)) {
                    if (!row.IsValid() || !['CitadelHudInfoFeed', 'CitadelHudBossKilled'].includes(row.paneltype)) continue;
                    if (event === 'killed' && !row.BHasClass('bossDied')) continue;
                    const actor = feedActor(row, top);
                    if (!actor) continue;
                    const signature = JSON.stringify([event, actor.side, actor.name]);
                    currentEntries.set(row, signature);
                    if (bossFeedEntries.get(row) !== signature) fresh.push(actor);
                }
                if (event === 'spent') {
                    for (const actor of fresh) {
                        if (actor.uniqueOnSide) spentRejuvenators[actor.side].set(actor.name, now);
                    }
                } else if (event === 'killed' && fresh.length === 1) {
                    midBoss = newMidBoss();
                    midBoss.killedBy = fresh[0].side;
                    midBoss.killedAt = sameFeed ? now : null;
                    changed = true;
                } else if (event === 'claimed') {
                    for (const {side, name, uniqueOnSide} of fresh) {
                        midBoss ??= newMidBoss();
                        midBoss.claimedBy = side;
                        midBoss.claimedAt = sameFeed ? now : null;
                        midBoss.claimId = session + ':claim:' + ++claimSequence;
                        (midBoss.claims ??= []).push({id: midBoss.claimId, side, player: name || null, at: midBoss.claimedAt});
                        midBoss.claims = midBoss.claims.slice(-12);
                        if (uniqueOnSide) spentRejuvenators[side].delete(name);
                        publishMidBoss(now);
                        changed = false;
                    }
                }
            }
            bossFeedEntries = currentEntries;
        }
        if (changed || midBoss && now - lastBossPacket >= 500) publishMidBoss(now);
    }

    function updateRiftWarningMarker(minimap, hide) {
        // The native MinimapKothSnippet's map_button.capture_point has its
        // own koth_warning animation, which also animates opacity. Suppress
        // only that single verified warning, not its native visibility or
        // classes (the sampler relies on those to observe the real phase).
        const candidates = hide ? minimap.FindChildrenWithClassTraverse('capture_point').filter(point =>
            validPanel(point) && point.visible !== false && point.BHasClass('map_button') &&
            point.BHasClass('koth_warning')) : [];
        const target = candidates.length === 1 && candidates[0].style ? candidates[0] : null;
        if (hiddenRiftWarning !== target) {
            if (hiddenRiftWarning) {
                try {
                    if (validPanel(hiddenRiftWarning)) {
                        // Both properties belong to the native warning stylesheet,
                        // so removing our override lets its new phase style win.
                        if (typeof hiddenRiftWarning.ClearPropertyFromCode === 'function') {
                            hiddenRiftWarning.ClearPropertyFromCode('opacity');
                            hiddenRiftWarning.ClearPropertyFromCode('animation-name');
                        } else {
                            hiddenRiftWarning.style.opacity = savedRiftWarningStyle.opacity;
                            hiddenRiftWarning.style.animationName = savedRiftWarningStyle.animationName;
                        }
                    }
                } catch (_) { /* Map replacement may invalidate its previous marker. */ }
            }
            hiddenRiftWarning = target;
            savedRiftWarningStyle = target ? {opacity: target.style.opacity || '',
                animationName: target.style.animationName || ''} : null;
        }
        if (target) {
            try {
                target.style.animationName = 'none';
                target.style.opacity = '0.0';
            } catch (_) { /* Keep phase sampling independent of marker styling. */ }
        }
    }

    function updateRift(minimap, top, now) {
        if (now < nextRiftCheck) return;
        nextRiftCheck = now + 100;
        const watching = !!top && minimap?.IsValid() && isSpectating(minimap);
        const phase = watching ? riftPhase(minimap) : null;
        const sameMap = minimap === riftMap;
        const wasWatching = riftWatching;
        riftWatching = watching;
        riftMap = minimap;
        if (!rift && !phase) {
            updateRiftWarningMarker(minimap, false);
            return;
        }
        const changed = !sameMap || rift?.phase !== phase;
        if (changed) {
            const witnessed = sameMap && rift?.phase === 'warning' && phase === 'spawned';
            const gameClock = labelText(top?.FindChildTraverse('GameTime'));
            const seconds = clockSeconds(gameClock);
            // The stock warning lasts 20 game seconds. A warning already in progress has no known start.
            riftWarningDeadline = sameMap && wasWatching && phase === 'warning' && seconds !== null ? seconds + 20 : null;
            rift = phase ? {
                id: witnessed ? rift.id : session + ':' + ++riftSequence,
                phase,
                spawnedAt: witnessed ? now : null,
                gameClock,
            } : null;
        }
        let hideWarning = false;
        if (rift?.phase === 'warning' && riftWarningDeadline !== null) {
            const seconds = clockSeconds(labelText(top?.FindChildTraverse?.('GameTime')));
            if (seconds !== null) {
                const remaining = riftWarningDeadline - seconds;
                rift.secondsUntil = Math.min(20, Math.max(0, remaining));
                rift.estimated = true;
                hideWarning = remaining > 15 && remaining <= 20;
            }
        }
        updateRiftWarningMarker(minimap, !ingameHudVisible && hideWarning);
        if (changed || now - lastRiftPacket >= 500) {
            logJson('[DOA-TELEMETRY] ', {version:1,kind:'rift',stream:session,rift,matchLifecycle,
                ...(identityPending ? {identityPending:true} : {}),...(matchIdentity ? {matchId:matchIdentity} : {})});
            lastRiftPacket = now;
        }
    }

    function logTelemetry(value) {
        const payload = encode({...value,matchLifecycle,
                                ...(identityPending ? {identityPending:true} : {}),
                                ...(matchIdentity ? {matchId:matchIdentity} : {})});
        const length = 650;
        const total = Math.ceil(payload.length / length);
        if (total > 36) return;
        sequence += 1;
        for (let index = 0; index < total; index += 1) {
            logJson('[DOA-TELEMETRY-PART] ', {
                session, sequence, index, total, part: payload.slice(index * length, (index + 1) * length),
            });
        }
    }

    function updateNativeFeed(minimap, top, now) {
        if (typeof doaReadNativeObjectiveRow !== 'function' || now < nextFeedCheck) return;
        nextFeedCheck = now + 50;
        const hud = top && minimap?.IsValid() && isSpectating(minimap) ? activeHud(minimap) : null;
        const candidate = hud?.FindChildTraverse('DataFeed')?.FindChildTraverse('EventFeed');
        const feed = validPanel(candidate) ? candidate : null;
        // Brief HUD/layout gaps are not new events. Leave the old journal
        // at its original TTL; never renew it while the source is missing.
        if (!feed && (hud === nativeFeedHud || !hud)) {
            if (activeUrnCarrier && urnCarry) {
                urnCarry.timerValid = false;
                urnCarry.confirmed = null;
            }
            activeUrnCarrier = readUrnCarrier ? readUrnCarrier(minimap, null, null, null, null) : null;
            return;
        }
        const sameFeed = !!feed && feed === nativeFeed;
        const gameClock = labelText(top?.FindChildTraverse('GameTime'));
        const seconds = clockSeconds(gameClock);
        const seek = sameFeed && seconds !== null && nativeFeedClock !== null && seconds < nativeFeedClock;
        if (seconds !== null || !sameFeed) nativeFeedClock = seconds;
        const canWitness = !seek && (sameFeed || (hud && hud === nativeFeedHud && !nativeFeed && !!feed));
        nativeFeedHud = hud;
        let changed = (!sameFeed || seek) && nativeFeedEvents.length > 0;
        if (!sameFeed || seek) {
            nativeFeed = feed;
            nativeFeedRows.clear();
            nativeFeedEvents = [];
            lastFeedPacket = 0;
            urnCarry = null;
            // A feed replacement is a new baseline. Existing rows in the
            // new tree cannot be timestamped as newly witnessed kills.
            if (changed) logTelemetry({version: 1, kind: 'world-feed', stream: session, events: []});
        }
        let newPickup = null;
        let delivered = false, dropped = false;
        // A pickup and the marker can be laid out on different ticks. Never
        // assign a delivery to a previous marker when a different one is up.
        const heldMarkers = players => players.filter(p => p.BHasClass('PlayerIsHoldingIdol') &&
            validPanel(p.FindChildTraverse('HeldIdolImage')));
        const playerMarkers = () => minimap.FindChildrenWithClassTraverse('map_button')
            .filter(p => validPanel(p) && p.visible !== false && p.BHasClass('player'));
        if (feed?.IsValid()) {
            const currentRows = new Map();
            const send = event => {
                // Each witnessed event goes straight to the log; do not
                // retransmit a large journal before the new kill is visible.
                logTelemetry({version: 1, kind: 'world-feed-delta', stream: session, events: [event]});
                if (!lastFeedPacket) lastFeedPacket = now;
                changed = true;
            };
            for (let index = 0; index < feed.GetChildCount(); index += 1) {
                const row = feed.GetChild(index);
                const prior = nativeFeedRows.get(row);
                const entry = doaReadNativeObjectiveRow(row);
                if (!entry) {
                    if (prior) currentRows.set(row, prior);
                    else if (!canWitness) currentRows.set(row, {entry: null, event: null});
                    continue;
                }
                if (prior && !prior.entry) {
                    currentRows.set(row, {entry, event: null});
                    continue;
                }
                const same = prior && prior.entry.kind === entry.kind &&
                    ['actor', 'target', 'actorSide', 'targetSide'].every(key =>
                        prior.entry[key] == null || entry[key] == null || prior.entry[key] === entry[key]);
                if (same) {
                    // Late label/reward details enrich a witnessed row, not
                    // a second kill or a longer display lifetime.
                    const merged = {...prior.entry};
                    for (const [key, value] of Object.entries(entry)) if (value != null) merged[key] = value;
                    const event = prior.event ? {...prior.event} : null;
                    if (event) for (const [key, value] of Object.entries(merged)) {
                        if (value != null) event[key] = value;
                    }
                    if (event?.actorFromMarker && (merged.actor || merged.actorSide && merged.actorSide !== prior.event.actorSide)) {
                        if (merged.actor !== prior.event.actor || merged.actorSide && merged.actorSide !== prior.event.actorSide) {
                            event.actor = merged.actor;
                            event.actorSide = merged.actorSide;
                            delete event.durationSeconds;
                        }
                        delete event.actorFromMarker;
                    }
                    currentRows.set(row, {entry: merged, event});
                    if (event && JSON.stringify(event) !== JSON.stringify(prior.event)) {
                        const at = nativeFeedEvents.findIndex(old => old.id === event.id);
                        if (at >= 0) {
                            nativeFeedEvents[at] = event;
                            send(event);
                        }
                    }
                    continue;
                }
                if (!canWitness) {
                    currentRows.set(row, {entry, event: null});
                    continue;
                }
                const event = {...entry, id: session + ':feed:' + ++nativeFeedSequence, at: now, gameClock};
                // A returned idol can also be emitted by world teardown,
                // after the actual end screen. It is not a player delivery.
                if (entry.kind === 'urnDelivery' && matchEnded) continue;
                if (entry.kind === 'kill' && urnCarry && event.target === urnCarry.name &&
                        (!event.targetSide || event.targetSide === urnCarry.side)) {
                    urnCarry = newPickup = null;
                    dropped = true;
                }
                if (entry.kind === 'urnPickup') {
                    delivered = dropped = false;
                    newPickup = sameFeed ? {name: entry.actor, side: entry.actorSide} : null;
                    urnCarry = sameFeed && entry.actor && entry.actorSide && seconds !== null
                        ? {name: entry.actor, side: entry.actorSide, seconds, at: now, map: minimap} : null;
                } else if (entry.kind === 'urnDelivery') {
                    newPickup = null;
                    delivered = true;
                    // The marker usually vanishes one layout tick before
                    // IdolReturned. Use the last verified holder of THIS pickup,
                    // independent of who is being spectated.
                    const held = urnCarry?.confirmed;
                    const present = held ? heldMarkers(playerMarkers()) : [];
                    if (held && held.map === minimap && now >= held.at && now-held.at <= 1000 &&
                            seconds !== null && seconds >= held.seconds && seconds-held.seconds <= 1 &&
                            (!present.length || present.length === 1 && present[0] === held.marker) &&
                            (!event.actor || event.actor === urnCarry.name) &&
                            (!event.actorSide || event.actorSide === urnCarry.side)) {
                        if (!event.actor) event.actorFromMarker = true;
                        event.actor = urnCarry.name;
                        event.actorSide = urnCarry.side;
                    }
                    if (Number.isInteger(urnCarry?.seconds) && seconds !== null && seconds >= urnCarry.seconds &&
                            urnCarry.name === event.actor && urnCarry.side === event.actorSide) {
                        event.durationSeconds = seconds - urnCarry.seconds;
                    }
                    urnCarry = null;
                }
                currentRows.set(row, {entry, event});
                nativeFeedEvents.push(event);
                nativeFeedEvents = nativeFeedEvents.slice(-12);
                send(event);
            }
            nativeFeedRows = currentRows;
        }
        if (readUrnCarrier && (changed || now >= nextCarrierCheck)) {
            nextCarrierCheck = now + 100;
            const clock = clockSeconds(labelText(top?.FindChildTraverse('GameTime')));
            const seek = clock !== null && lastCarrierClock !== null && clock < lastCarrierClock;
            lastCarrierClock = clock;
            const canTrack = sameFeed && validPanel(feed) && !seek && !matchEnded && isSpectating(minimap);
            const players = canTrack ? playerMarkers() : [];
            const holders = heldMarkers(players);
            const marker = !delivered && !dropped && holders.length === 1 ? holders[0] : null;
            const team = marker && minimapMarkerTeam(marker);
            const side = team === 'left' ? 2 : team === 'right' ? 3 : null;
            let selected = null;
            if (side && marker.BHasClass('spectate') && players.filter(p => p.BHasClass('spectate')).length === 1) {
                const teamPanel = top.FindChildTraverse(side === 2 ? 'TeamFriendly' : 'TeamEnemy');
                const targets = doaSpectatorCards(teamPanel).filter(card => card.BHasClass('SpectatorTarget'));
                const name = labelText(firstLabel(activeHud(minimap).FindChildTraverse('spectate_target'), 'playerName'));
                if (name && targets.length === 1 && labelText(firstLabel(targets[0], 'PlayerName')) === name)
                    selected = {name, side};
            }
            const previousCarrier=activeUrnCarrier;
            if (marker && !newPickup && urnCarry?.map === minimap && !urnCarry.sawMarker &&
                    now >= urnCarry.at && now-urnCarry.at <= 1000 && clock !== null &&
                    clock >= urnCarry.seconds && clock-urnCarry.seconds <= 1) {
                newPickup = {name:urnCarry.name, side:urnCarry.side};
            }
            if (urnCarry && holders.length) urnCarry.sawMarker = true;
            activeUrnCarrier = readUrnCarrier(minimap, marker, side, newPickup, selected);
            if (activeUrnCarrier?.name && clock !== null) {
                // A new holder can be independently verified by the stock
                // marker and two matching selections even without a pickup.
                // Keep the name, never borrow another player's pickup time.
                if (activeUrnCarrier.name !== urnCarry?.name || activeUrnCarrier.side !== urnCarry?.side) {
                    urnCarry = {...activeUrnCarrier, timerValid:false};
                }
                urnCarry.confirmed = {map:minimap, marker, at:now, seconds:clock};
            } else if (urnCarry && (!canTrack || holders.length)) {
                urnCarry.confirmed = null;
            }
            // The marker can vanish before the delivery row arrives. Preserve
            // the pickup timestamp for the feed but stop showing a live timer.
            if (previousCarrier && !activeUrnCarrier && !newPickup && urnCarry) urnCarry.timerValid = false;
        }
        if (nativeFeedEvents.length && now - lastFeedPacket >= 1500) {
            // Periodic journal recovery remains bounded. Very long Unicode
            // names can exceed the native console packet limit even at 12
            // rows; recover each row separately rather than losing the lot.
            const packet = {version: 1, kind: 'world-feed', stream: session, events: nativeFeedEvents};
            if (encode(packet).length <= 650 * 36) logTelemetry(packet);
            else for (const event of nativeFeedEvents)
                logTelemetry({version: 1, kind: 'world-feed-delta', stream: session, events: [event]});
            lastFeedPacket = now;
        }
    }

    function rosterHealth(row, spectating) {
        const bar = row.FindChildTraverse('HealthBar');
        if (!bar?.IsValid()) return undefined;
        if (row.BHasClass('Dead')) return 0;
        const shown = row.BHasClass('HealthVisible');
        if (!spectating && !shown) return undefined;
        const contents = bar.FindChildTraverse('HealthBar_Contents');
        const fill = contents?.FindChildTraverse('HealthBar_Fill');
        if (!fill?.IsValid() || fill.visible === false) return undefined;
        const clip = /^rect\(\s*([\d.]+)%\s*,\s*[\d.]+%\s*,\s*([\d.]+)%\s*,\s*[\d.]+%\s*\)$/.exec(fill.style?.clip?.trim());
        if (clip) {
            const visible = Number(clip[2]) - Number(clip[1]);
            if (visible >= 0 && visible <= 100 && (shown || visible !== 100)) return Math.round(visible);
        }
        const percentage = /^(\d{1,3}(?:\.\d+)?)%$/.exec(fill.style?.height?.trim());
        if (percentage) {
            const value = Number(percentage[1]);
            if (value <= 100 && (shown || value !== 100)) return Math.round(value);
        }
        const height = contents.actuallayoutheight;
        const filled = fill.actuallayoutheight;
        if (Number.isFinite(height) && Number.isFinite(filled) && height > 0 &&
                (filled > 0 || filled === 0 && shown) && (filled < height || shown && filled === height)) {
            return Math.round(100 * filled / height);
        }
    }

    function nativeInvestment(row,hud=null) {
        const graph=row?.FindChildTraverse?.('ItemBarGraph');
        const topGraph=validPanel(graph)&&graph.paneltype==='CitadelHudItemBarGraph';
        const active=hud?.FindChildTraverse?.('hudActivePlayerStats');
        if(!topGraph&&!validPanel(active))return undefined;
        function basis(container,horizontal) {
            const bar=container?.FindChildTraverse('ProgressBar');
            if(!validPanel(container)||!validPanel(bar))return null;
            const min=bar.min,max=bar.max,value=bar.value;
            if([min,max,value].every(Number.isFinite)&&max>min&&value>=min&&value<=max)
                return Math.round(10000*(value-min)/(max-min));
            const fill=(bar.FindChildrenWithClassTraverse?.('ProgressBarLeft')||[]);
            if(fill.length!==1||!validPanel(fill[0]))return null;
            const dimension=horizontal?'actuallayoutwidth':'actuallayoutheight';
            const total=bar[dimension],amount=fill[0][dimension];
            if(Number.isFinite(total)&&total>0&&Number.isFinite(amount)&&amount>=0&&amount<=total)
                return Math.round(10000*amount/total);
            const percent=/^(\d{1,3}(?:\.\d+)?)%$/.exec(fill[0].style?.[horizontal?'width':'height']?.trim()||'');
            return percent&&Number(percent[1])<=100?Math.round(100*Number(percent[1])):null;
        }
        const result={};
        for(const [key,id,activeId] of [['weapon','WeaponBarContainer','WeaponBarGraph'],['vitality','ArmorBarContainer','VitalityBarGraph'],['spirit','TechBarContainer','SpiritBarGraph']]) {
            const bp=(topGraph?basis(graph.FindChildTraverse(id),false):null)??
                (validPanel(active)?basis(active.FindChildTraverse(activeId),true):null);
            if(Number.isInteger(bp)&&bp>=0&&bp<=10000)result[key]=bp;
        }
        return Object.keys(result).length?result:undefined;
    }

    function playerRows(team, side, now, spectating, offset = null) {
        const result = [];
        for (const [index,row] of doaSpectatorCards(team).entries()) {
            const name = doaPlayerName(row);
            if (!name) continue;
            const portrait = row.FindChildTraverse('HeroImageArea') || row;
            const position = portrait.GetPositionWithinWindow?.();
            const portraitX = position?.x ?? position?.[0];
            const ready = row.BHasClass?.('HasRejuvenator') || row.BHasClass?.('HasRebirthAndRejuv');
            const spentAt = spentRejuvenators[side].get(name);
            const rejuvenator = spentAt === undefined ? (ready ? 'ready' : null) :
                (now - spentAt < spentBadgeLifetime ? 'spent' : null);
            const hpPercent = rosterHealth(row, spectating);
            const unlocked = !!row.BHasClass?.('UltimateUnlocked');
            const ultimate = row.FindChildTraverse('UltimateStatus')?.IsValid()
                ? {unlocked, ready: unlocked && !!row.BHasClass?.('UltimateCooldownReady')} : undefined;
            result.push({
                name,
                cameraSlot: offset === null ? undefined : offset + index + 1,
                portraitX: Number.isFinite(portraitX) ? portraitX : undefined,
                ...doaCardStats(row, !matchEnded),
                respawn: labelText(firstLabel(row, 'RespawnTimer')),
                hpPercent,
                nativeInvestment: spectating?nativeInvestment(row):undefined,
                ultimate,
                ...(rejuvenator ? {rejuvenator} : {}),
            });
        }
        return result;
    }

    function visibleLabels(panel, count) {
        const result = [];
        if (!panel) return result;
        const pending = [panel];
        for (let seen = 0; pending.length && seen < 150 && result.length < count; seen += 1) {
            const child = pending.pop();
            if (!child || !child.IsValid() || child.visible === false) continue;
            if (child.paneltype === 'Label') {
                const text = labelText(child);
                if (text) result.push({ id: child.id || null, text });
                continue;
            }
            for (let i = child.GetChildCount() - 1; i >= 0; i -= 1) pending.push(child.GetChild(i));
        }
        return result;
    }

    function upgradeLevel(slot) {
        const tiers = [0, 1, 2, 3].filter(level => slot.BHasClass?.('Tier' + level));
        if (tiers.length === 1) return tiers[0];
        if (tiers.length) return undefined;
        const holder = slot.FindChildTraverse('ReadOnlyPipsContainer');
        const pips = holder?.FindChildrenWithClassTraverse('readOnlyPip')?.filter(pip => pip.IsValid());
        return pips?.length === 3 ? pips.filter(pip => pip.BHasClass('upgraded')).length : undefined;
    }

    function abilitySlots(panel, limit, signature = false, itemSlots = false, activeItems = false) {
        if (!panel) return [];
        const result = [];
        const slots = panel.FindChildrenWithClassTraverse('ability_container');
        for (const [slotIndex, slot] of slots.entries()) {
            if (result.length >= limit) break;
            const position = activeItems && slots.length === 4 ? {index: slotIndex} : {};
            if (!slot.IsValid() || slot.visible === false) continue;
            const keyboard = labelText(slot.FindChildTraverse('KeyboardLetter'));
            if (slot.BHasClass?.('NoAbility')) {
                if (itemSlots && (keyboard || position.index != null)) result.push({...position, key: keyboard, empty: true});
                continue;
            }
            const name = labelText(firstLabel(slot, 'ability_name'));
            // Panorama keeps the last timer text when the native CSS hides it.
            const showingCooldown = slot.BHasClass?.('cooling_down') &&
                !['active', 'toggled_on', 'channeling'].some(state => slot.BHasClass(state));
            const text = showingCooldown ? labelText(firstLabel(slot, 'cooldown_timer')) : null;
            const seconds = text && /^\d{1,3}(?:[.,]\d{1,2})?$/.test(text) ? Number(text.replace(',', '.')) : null;
            let image = null;
            const artwork = slot.FindChildTraverse('ability_image');
            if (artwork) {
                try {
                    const source = typeof artwork.GetImage === 'function' ? artwork.GetImage() : artwork.src;
                    if (typeof source === 'string' && source.length < 240) image = source;
                } catch (_) {}
            }
            if (name || keyboard || image || seconds > 0) {
                const level = signature ? upgradeLevel(slot) : undefined;
                const bonus = signature && slot.BHasClass('hasBonusCounter')
                    ? labelText(firstLabel(slot, 'bonusCounter')) : null;
                const stackCount = bonus && /^(?:[x×+]\s*)?(\d{1,6})$/i.exec(bonus);
                const stacks = stackCount ? Number(stackCount[1]) : undefined;
                const charges = signature && slot.BHasClass('uses_charges')
                    ? readNumber(slot.FindChildTraverse('charges')) ?? undefined : undefined;
                const unlocked = !signature ? undefined : slot.BHasClass('not_trained') ? false :
                    slot.BHasClass('trained') ? true : undefined;
                result.push({ ...position, name, key: keyboard, cooldown: seconds, image, level, stacks, charges, unlocked });
            }
        }
        return result;
    }

    function hasAncestorClass(panel, name) {
        for (let node = panel; node; node = node.GetParent?.()) {
            if (node.BHasClass?.(name)) return true;
        }
        return false;
    }

    function visibleResource(parent, name) {
        const panels = parent.FindChildrenWithClassTraverse(name)
            .filter(panel => panel.IsValid() && panel.visible !== false);
        return panels.length === 1 ? panels[0] : undefined;
    }

    function staminaFromReticle(pips) {
        // The native dash reticle starts at 135 degrees and divides 93 degrees
        // into equal slots, leaving a three-degree gap after each charge.
        const pitch = 93 / pips.length;
        const full = pitch - 3;
        const tolerance = .03;
        const sectors = [];
        for (const pip of pips) {
            const clip = pip.FindChildTraverse('progress')?.style?.clip;
            const angles = /^radial\([^,]+,\s*(-?[\d.]+)deg,\s*(-?[\d.]+)deg\s*\)$/.exec(clip?.trim());
            if (!angles) return undefined;
            const start = Number(angles[1]);
            const sweep = Math.abs(Number(angles[2]));
            if (!Number.isFinite(start) || !Number.isFinite(sweep) || sweep > full + tolerance) return undefined;
            sectors.push({start, sweep, pip});
        }
        sectors.sort((left, right) => left.start - right.start);
        if (sectors.some(({start}, index) => Math.abs(start - (135 + index * pitch)) > tolerance)) return undefined;
        return sectors.filter(({sweep, pip}) => sweep >= full - tolerance &&
            !['charging', 'draining', 'disabled'].some(name => pip.BHasClass(name))).length;
    }

    // A final board is a separate panel from the live top bar. Only attach
    // counters from this match, never a previously opened history screen.
    function terminalPlayers(top, identity) {
        try {
            if (identity && identity !== matchIdentity) return;
            let tree = root;
            for (let i=0; i<10 && tree.GetParent?.()?.IsValid(); i++) tree=tree.GetParent();
            const boards = (tree.FindChildrenWithClassTraverse?.('ScoreboardScrollContainer') || [])
                .filter(p => visibleMap(p) && p.GetParent()?.paneltype === 'CitadelPostGameScoreboardNew');
            const board = boards.length === 1 ? boards[0] : null;
            const boardId = board && (doaPlayerVariable(board.GetParent(), '{s:match_id}') ||
                doaPlayerVariable(board.GetParent(), '{i:match_id}'));
            const result = [];
            for (const [side,team] of [[2,'TeamFriendly'],[3,'TeamEnemy']]) {
                // When only HUD Manager knows the Match ID, send the board's
                // own ID for the lifecycle reader to check. Never trust a
                // name or a simply open history panel as match evidence.
                const post = board && /^[1-9]\d{7,19}$/.test(boardId) && (!matchIdentity || boardId === matchIdentity);
                const cards = post ? board.FindChildTraverse('Team'+(side-1))?.FindChildrenWithClassTraverse('PlayerRow')
                    : doaSpectatorCards(top?.FindChildTraverse(team));
                for (const card of cards || []) {
                    if (!post) {
                        const {hero, heroId, kills, deaths, assists} = doaCardStats(card);
                        result.push({side,name:doaPlayerName(card),hero,heroId,kills,deaths,assists});
                        continue;
                    }
                    const name = doaPanelField(card,'PlayerName') || doaPlayerVariable(card.GetParent(),'{s:player_name}');
                    const row = {side,name,hero:doaPanelField(card,'HeroName'),boardMatchId:boardId};
                    // Valve uses MVP_Rank1 for the trophy. Rank2 and Rank3
                    // share the honorable-mention image, present on every row.
                    const owner = card.GetParent();
                    if (owner?.BHasClass('Player')) {
                        const ranks = [1,2,3].filter(rank => owner.BHasClass('MVP_Rank'+rank));
                        if (ranks.length === 1) row.mvpRank = ranks[0];
                    }
                    const id = doaPlayerVariable(card.GetParent(),'{i:hero_id}');
                    if (/^[1-9]\d{0,6}$/.test(id)) row.heroId=Number(id);
                    for (const [key,label,token] of [['kills','KillsValue','player_kills'],['deaths','DeathsValue','player_deaths'],
                        ['assists','AssistsValue','player_assists'],['heroDamage','PlayerDmgValue','player_dmg'],
                        ['objectiveDamage','ObjDmgValue','obj_dmg'],['heroHealing','HealingValue','player_healing'],['netWorth','SoulsValue','net_worth']]) {
                        const shown=doaPanelField(card,label);
                        const bound=doaObjectiveInteger(doaPlayerVariable(card.GetParent(),'{i:'+token+'}'));
                        const value=doaObjectiveInteger(shown) ?? (bound>0 ? bound : undefined);
                        if (Number.isInteger(value)) row[key]=value;
                    }
                    result.push(row);
                }
            }
            if (result.length && result.length<=12 && encode(result).length<18000) return result;
        } catch (_) {} // Optional fields must never suppress the native end.
    }

    function readQuickBuy(hud, result) {
        try {
            const next = hud.FindChildTraverse('CitadelHudQuickbuy')?.FindChildTraverse('QuickbuyNext');
            if (next?.IsValid() && visibleMap(next)) {
                const name = doaPanelField(next, 'ModName') || doaPlayerVariable(next, '{s:quickbuy_item_name}');
                if (name && !/^[#{—-]/.test(name)) {
                    const icon = next.FindChildTraverse('ModIcon');
                    result.quickBuy = {name};
                    try {
                        const image = icon?.GetImage?.() || icon?.src;
                        if (typeof image === 'string' && image.length < 256) result.quickBuy.image=image;
                    } catch (_) {}
                }
            }
        } catch (_) {} // The queue may be removed during a purchase.
    }

    function selectedResources(minimap, hud) {
        if (!minimap?.IsValid() || !isSpectating(minimap)) return {};
        const result = {};
        const gold = hud.FindChildTraverse('gold_and_ap_container');
        const balance = doaSpendableSouls(gold);
        if (balance !== undefined) result.spendableSouls = balance;
        readQuickBuy(hud, result);
        const insecureText = soulLabel(gold, 'hudDeathGoldLabel')?.replace(/[\s\u00a0\u202f]/g, '');
        // Never use the spendable balance as unsecured or total souls.
        if (/^\d{1,9}$/.test(insecureText ?? '')) result.insecureSouls = Number(insecureText);
        const crosshair = hud.FindChildTraverse('crosshair');
        if (!crosshair?.IsValid() || !hasAncestorClass(crosshair, 'view_is_in_eye')) return result;

        const gun = visibleResource(crosshair, 'ability_element_gun');
        const magazine = gun?.FindChildTraverse('ammo_panel');
        if (magazine?.IsValid() && magazine.visible !== false) {
            if (hasAncestorClass(magazine, 'infinite_ammo')) {
                result.ammoInfinite = true;
            } else {
                const ammo = readNumber(firstLabel(magazine, 'weapon_ammo'));
                const maxAmmo = readNumber(firstLabel(magazine, 'weapon_ammo_max'));
                if (ammo !== null && maxAmmo > 0) Object.assign(result, {ammo, maxAmmo});
            }
        }

        const dash = visibleResource(crosshair, 'ability_element_charges');
        const charges = dash?.BHasClass('active') ? dash.FindChildTraverse('charges_container') : null;
        const pips = charges?.FindChildrenWithClassTraverse('charge')
            .filter(pip => pip.IsValid() && pip.visible !== false && pip.BHasClass('has_charge')) ?? [];
        if (pips.length && pips.length <= 16) {
            result.maxStamina = pips.length;
            const stamina = staminaFromReticle(pips);
            if (stamina !== undefined) result.stamina = stamina;
        }

        const invisibility = hud.FindChildTraverse('gameplay_hud_alive')?.FindChildTraverse('invisibility');
        if (invisibility?.IsValid()) {
            result.invisible = invisibility.BHasClass('is_invisible');
            const modes = ['spotted', 'hidden', 'fully'].filter(state => invisibility.BHasClass('invis_' + state));
            result.invisibility = result.invisible ? (modes.length === 1 ? modes[0] : 'invisible') : 'visible';
        }
        return result;
    }

    function clockSeconds(text) {
        const clock = /^(\d{1,4}):([0-5]\d)$/.exec(text || '');
        return clock ? Number(clock[1]) * 60 + Number(clock[2]) : null;
    }

    function midBossCountdown(top, minimap, gameClock) {
        const clock = clockSeconds(gameClock);
        if (bossAvailableMap !== minimap) bossSpawnedAt = null;
        bossAvailableMap = minimap;
        bossAvailable = false;
        if (matchEnded || clock === null || !minimap?.IsValid() || !isSpectating(minimap)) {
            bossSpawnedAt = null;
            bossCountdown = null;
            return null;
        }
        const topTimer = top.FindChildTraverse('RejuvenatorTimer');
        const marker = minimap.FindChildrenWithClassTraverse('mid_boss')
            .find(panel => panel.IsValid() && panel.BHasClass('map_button'));
        if (topTimer?.BHasClass('midboss_available') || marker?.BHasClass('midboss_spawned')) {
            bossAvailable = true;
            if (bossCountdown?.map === minimap && bossCountdown.deadline !== null &&
                clock >= bossCountdown.clock && clock - bossCountdown.clock <= 3 &&
                Math.abs(clock - bossCountdown.deadline) <= 3) bossSpawnedAt = Date.now();
            bossCountdown = null;
            return null;
        }
        bossSpawnedAt = null;
        if (bossCountdown?.map !== minimap || clock < bossCountdown.clock || clock - bossCountdown.clock > 10) {
            bossCountdown = {map: minimap, clock, deadline: null, mapSeconds: null};
        }
        const state = bossCountdown;
        const topSeconds = topTimer?.BHasClass('midboss_cooldown') && !topTimer.BHasClass('has_rejuv')
            ? clockSeconds(labelText(topTimer.FindChildTraverse('MidbossTimerLabel'))) : null;
        const mapSeconds = clockSeconds(labelText(firstLabel(marker, 'midboss_timer'))?.replace(/<[^>]+>/g, ''));
        if (state.deadline === null && topSeconds !== null) {
            state.deadline = clock + topSeconds;
        } else if (state.deadline === null && mapSeconds !== null && state.mapSeconds !== null) {
            const decrease = state.mapSeconds - mapSeconds;
            if (decrease > 0 && decrease <= clock - state.clock + 1) state.deadline = clock + mapSeconds;
        }
        // Native labels can update late or before the match clock. Once verified,
        // keep one deadline until spawn/seek resets it so labels cannot add or skip seconds.
        // Rejuvenator charges also hide the top-bar label without clearing its text.
        // Only the match clock advances the countdown, including across game pauses.
        state.clock = clock;
        state.mapSeconds = mapSeconds;
        const remaining = state.deadline === null ? 0 : state.deadline - clock;
        return remaining > 0 ? Math.floor(remaining / 60) + ':' + String(remaining % 60).padStart(2, '0') : null;
    }

    function nativePaused() {
        const pause = root.FindChildTraverse('PausedInfo');
        if (pause?.paneltype !== 'CitadelPaused' || !pause.IsValid()) return undefined;
        const label = pause.FindChildTraverse('PausedGameContainer')?.FindChildTraverse('PausedLabel');
        return label?.IsValid() ? hasAncestorClass(label, 'gameIsPaused') : undefined;
    }

    // Valve's live CitadelObjectivesMap exposes numbered icons and an Alive class.
    // In a three-lane match icon 2 is unused, even though its panel still exists.
    function structureRows(top, spectating) {
        const map = spectating && top.FindChildTraverse('ObjectivesMap');
        if (!map?.IsValid?.() || map.paneltype !== 'CitadelObjectivesMap') return null;
        const three = hasAncestorClass(map, 'ThreeLane');
        const four = hasAncestorClass(map, 'FourLane');
        if (three === four) return null;
        const lanes = three ? [1, 3, 4] : [1, 2, 3, 4];
        const rows = {};
        let initialized = false;
        for (const [team, side] of [[1, 2], [2, 3]]) {
            const read = (suffix, group) => {
                const icon = map.FindChildTraverse('Team' + team + suffix);
                if (!icon?.IsValid() || !icon.BHasClass('Icon') || !icon.BHasClass('Team' + team) ||
                    !icon.BHasClass(group)) return null;
                const alive = icon.BHasClass('Alive');
                if (alive) initialized = true;
                return alive;
            };
            const base = read('Core', 'Core');
            const titan = read('Titan', 'Titan');
            rows[side] = {
                guardians: lanes.map(lane => read('Tier1_' + lane, 'Tier1')),
                walkers: lanes.map(lane => read('Tier2_' + lane, 'Tier2')),
                ...(base !== null ? {base} : {}),
                ...(titan !== null ? {titan} : {}),
            };
        }
        // A newly attached or stale widget has only the default inactive styles.
        return initialized ? rows : null;
    }

    function publishRoster(top, minimap) {
        const gameClock = labelText(top.FindChildTraverse('GameTime'));
        const now = Date.now();
        const spectating = !!minimap?.IsValid() && isSpectating(minimap);
        const structures = structureRows(top, spectating);
        const patronHealth = spectating && !matchEnded && typeof doaPatronHealth === 'function'
            ? doaPatronHealth(activeHud(minimap)) : {};
        const leftSlots=doaSpectatorCards(top.FindChildTraverse('TeamFriendly')).length;
        const rightSlots=doaSpectatorCards(top.FindChildTraverse('TeamEnemy')).length;
        const verifiedSlots=spectating && leftSlots===rightSlots && [4,6].includes(leftSlots);
        const teams = [[2, 'Friendly'], [3, 'Enemy']].map(([side, relation]) => {
            const team = top.FindChildTraverse('Team' + relation);
            const score = top.FindChildTraverse('TeamScore' + relation);
            const netWorth = labelText(firstLabel(score, 'ScoreLabel'));
            const charges = top.FindChildTraverse('Rejuvenator' + relation);
            const rejuv = [1, 2, 3, 4].filter(value => charges?.BHasClass?.('RejuvCount_' + value));
            return {
                side,
                netWorth: netWorth ? netWorth.replace(/<[^>]+>/g, '').trim() : null,
                kills: readNumber(firstLabel(top, relation + 'Kills')),
                rejuvenatorCharges: rejuv.length === 1 ? rejuv[0] : undefined,
                players: playerRows(team, side, now, spectating, verifiedSlots ? (side===2 ? 0 : leftSlots) : null),
                ...(structures ? {structures: structures[side]} : {}),
            };
        });
        if (activeUrnCarrier) {
            const matches = teams.find(team => team.side === activeUrnCarrier.side)?.players
                .filter(player => player.name === activeUrnCarrier.name);
            if (matches?.length === 1) {
                matches[0].carryingUrn = true;
                const seconds=clockSeconds(gameClock);
                if (urnCarry && urnCarry.timerValid !== false && urnCarry.name===activeUrnCarrier.name && urnCarry.side===activeUrnCarrier.side &&
                    seconds!==null && seconds>=urnCarry.seconds) matches[0].urnCarriedSeconds=seconds-urnCarry.seconds;
            }
        }
        const objectiveBars = spectating && !matchEnded && typeof doaVisibleObjectiveBars === 'function'
            ? doaVisibleObjectiveBars(activeHud(minimap)) : [];
        const midBossTimer = midBossCountdown(top, minimap, gameClock);
        const midBossPercent = bossAvailable && typeof doaMidBossPercent === 'function'
            ? doaMidBossPercent(activeHud(minimap)) : null;
        logTelemetry({
            version: 1,
            kind: 'roster',
            stream: session,
            paused: nativePaused(),
            gameClock,
            midBossTimer,
            ...(bossAvailable ? {midBossAvailable: true} : {}),
            ...(midBossPercent !== null ? {midBossPercent} : {}),
            ...(Object.keys(patronHealth).length ? {patronHealth} : {}),
            objectiveBars, objectiveSelection: selection,
            ...(bossAvailable && bossSpawnedAt !== null ? {midBossSpawnedAt: bossSpawnedAt} : {}),
            matchEnded,
            sampledAt: now,
            ...(matchEnded ? {finalEvidence:'native-visible-match-end', ...(matchWinner !== null ? {winningSide:matchWinner} : {})}
                           : {nativeMatchLive: spectating && teams.some(team=>team.players.length > 0)}),
            ...(nativeObjectivesVisible ? {nativeObjectivesVisible: true} : {}),
            midBossRespawnAt: midBossTimer ? bossCountdown.deadline : null,
            teams,
        });
    }

    function directorReady(top, selected, switching) {
        return !!top && !!selected?.player && !switching && !matchEnded && spectatorInputReady(top);
    }

    function spectatorInputReady(top) {
        // The native Escape/settings classes are on ancestors of the HUD.
        // Leave typed input to the game and ignore both camera and HUD shortcuts here.
        for (let panel = top; validPanel(panel); panel = panel.GetParent?.()) {
            if (['InEscapeMenu','SettingsVisible','InHideout'].some(c => panel.BHasClass?.(c))) return false;
        }
        for (let panel = root; validPanel(panel); panel = panel.GetParent?.()) {
            if (['InEscapeMenu','SettingsVisible','InHideout'].some(c => panel.BHasClass?.(c))) return false;
        }
        const chat=root.FindChildTraverse?.('Chat');
        if (validPanel(chat) && (chat.HasKeyFocus?.() || chat.HasDescendantKeyFocus?.() ||
                chat.FindChildTraverse?.('ChatInput')?.HasKeyFocus?.())) return false;
        return true;
    }

    let ingameHudVisible = false;
    let ingameHudLifecycle = 0;
    let hudKeyRegistered = false;
    let lastHudKey = -Infinity;

    function setIngameHud(visible) {
        ingameHudVisible = visible;
        ingameHudLifecycle = matchLifecycle;
        nextHudRefresh = nextMinimapUpdate = nextRiftCheck = 0;
        // The numbers and the status logo are owned by separate Panorama scripts.
        const value = visible ? '1' : '0';
        root.SetAttributeString?.('doa_ingame_hud', value);
        let common = root;
        for (let i = 0; i < 12 && validPanel(common.GetParent?.()); i++) common = common.GetParent();
        if (common !== root) common.SetAttributeString?.('doa_ingame_hud', value);
    }

    function toggleIngameHud(event) {
        if (!validPanel(root) || matchEnded || !validPanel(matchMap) || !isSpectating(matchMap) ||
                (root.GetAttributeString && root.GetAttributeString('doa_hud_key_owner', session) !== session) ||
                !spectatorInputReady(matchMap)) return;
        const now = Date.now();
        if (activeMinimap(now) !== matchMap) return;
        const repeat = event?.repeat === true || now - lastHudKey < 240;
        lastHudKey = now;
        if (repeat) return;
        // The next sampler tick applies the original mask or restores the saved
        // inline styles, and publishes the same choice to every live renderer.
        setIngameHud(!ingameHudVisible);
    }

    function syncIngameHud(minimap) {
        const key = nativeHudOptions?.ingameHudKey;
        if (!key) return;
        if (ingameHudVisible && (matchEnded || ingameHudLifecycle !== matchLifecycle)) setIngameHud(false);
        if (hudKeyRegistered || !isSpectating(minimap) || matchEnded) return;
        hudKeyRegistered = true;
        try {
            setIngameHud(false);
            root.SetAttributeString?.('doa_hud_key_owner', session);
            if (typeof $.RegisterKeyBind !== 'function' || $.RegisterKeyBind('', key, toggleIngameHud) === false) {
                $.Msg('[DOA-PANORAMA] HUD key unavailable: ' + key);
                return;
            }
            $.Msg('[DOA-PANORAMA] HUD key registered: ' + key);
        } catch (error) {
            $.Msg('[DOA-PANORAMA] HUD key unavailable: ' + String(error));
        }
    }

    function publishFrame(top, selected, now, switching = false, hud = null) {
        const gameClock = labelText(top?.FindChildTraverse('GameTime'));
        const paused = nativePaused();
        const cameraReady = directorReady(top, selected, switching);
        const objectiveBars = selected && hud && !switching && !matchEnded && typeof doaVisibleObjectiveBars === 'function'
            ? doaVisibleObjectiveBars(hud) : [];
        const frameKey = JSON.stringify([gameClock, paused, selected, switching, matchEnded, cameraReady, objectiveBars]);
        if (frameKey === lastFrameKey && now - lastFrame < 250) return;
        logTelemetry({ version: 1, kind: 'frame', stream: session, selection,
                       sampledAt: now, gameClock, paused, matchEnded, directorReady: cameraReady,
                       objectiveBars, objectiveSelection: selection,
                       ...(matchEnded ? {finalEvidence:"native-visible-match-end", ...(matchWinner !== null ? {winningSide:matchWinner} : {})} : {}), selected, ...(switching ? {switching} : {}) });
        lastFrameKey = frameKey;
        lastFrame = now;
    }

    function restoreTerminalMap() {
        for (const [panel, saved] of terminalMapStyles) {
            try {
                if (!validPanel(panel)) continue;
                if (saved.visible !== undefined && panel.visible !== saved.visible) panel.visible = saved.visible;
                for (const property of ['visibility','opacity']) {
                    if (!saved[property] && typeof panel.ClearPropertyFromCode === 'function')
                        panel.ClearPropertyFromCode(property);
                    else panel.style[property] = saved[property];
                }
            } catch (_) { /* Valve can destroy its panel during the cinematic. */ }
        }
        terminalMapStyles.clear();
    }

    function resetMinimapLifecycle() {
        restoreTerminalMap();
        terminalMapUntil = null;
        terminalMapTriggered = false;
        lastMapBases = {};
        lastMapClock = null;
        verifiedMinimap = null;
        minimapGeneration += 1;
    }

    function renderedMinimap(map) {
        const area = p => validPanel(p) && p.actuallayoutwidth !== 0 && p.actuallayoutheight !== 0;
        const container = validPanel(map) ? map.FindChildTraverse?.('minimap_container') : null;
        const native = container?.FindChildTraverse?.('hud_minimap');
        return Boolean(area(map) && area(container) && area(native) && visibleMap(native,true));
    }

    function terminalMinimap(minimap, hud, top, end, now) {
        syncIngameHud(minimap);
        const enabled = nativeHudOptions?.elements?.minimap !== false;
        const sameHud = matchHud === hud;
        const seconds = clockSeconds(labelText(top?.FindChildTraverse('GameTime')));
        if (!sameHud || (seconds !== null && lastMapClock !== null && seconds < lastMapClock)) {
            resetMinimapLifecycle();
        }
        if (seconds !== null) lastMapClock = seconds;
        const live = !matchEnded && sameHud && isSpectating(minimap) && renderedMinimap(minimap);
        if (live) verifiedMinimap = minimap;
        if (!matchEnded && sameHud && verifiedMinimap) {
            const rows = top?.FindChildTraverse ? structureRows(top,true) || {} : {};
            const coreFell = [2,3].some(side=>lastMapBases[side] === true && rows[side]?.base === false);
            for (const side of [2,3])
                if (typeof rows[side]?.base === 'boolean') lastMapBases[side] = rows[side].base;
            const endVisible = end?.paneltype === 'CitadelHudMatchEnd' && end.BHasClass('ShowMatchEnd');
            if (!terminalMapTriggered && (coreFell || endVisible)) {
                terminalMapTriggered = true;
                terminalMapUntil = now + 8000;
            }
        }
        if (ingameHudVisible || !enabled || !sameHud || matchEnded || terminalMapUntil === null || now >= terminalMapUntil) {
            restoreTerminalMap();
            if (matchEnded || now >= terminalMapUntil) terminalMapUntil = null;
            return minimap;
        }
        // Keep the very same verified Valve panel, never any new/unknown HUD.
        // If it has already been destroyed, the bounded image fallback is
        // handled by the manager, not by reconstructing a fake minimap.
        if ((wantsMinimapOnly || nativeHudOptions?.elements?.minimap === true) &&
                (!minimap || minimap === verifiedMinimap) && validPanel(verifiedMinimap) &&
                activeHud(verifiedMinimap) === hud) {
            const container = verifiedMinimap.FindChildTraverse('minimap_container');
            const native = container?.FindChildTraverse('hud_minimap');
            if (validPanel(container) && validPanel(native)) {
                for (const panel of [verifiedMinimap,container,native]) {
                    if (!terminalMapStyles.has(panel)) terminalMapStyles.set(panel,{
                        visible:panel.visible,visibility:panel.style.visibility || '',opacity:panel.style.opacity || '',
                    });
                    if (panel.visible === false) panel.visible = true;
                    panel.style.visibility = 'visible';
                    panel.style.opacity = '1.0';
                }
                return verifiedMinimap;
            }
        }
        return minimap;
    }

    function publishMinimapState(minimap, now) {
        if (!verifiedMinimap && !matchEnded && !matchHud) return;
        const enabled = nativeHudOptions?.elements?.minimap !== false;
        const visible = enabled && !matchEnded && renderedMinimap(minimap);
        const until = enabled && !matchEnded && terminalMapUntil !== null && now < terminalMapUntil
            ? terminalMapUntil : undefined;
        const state = {generation:minimapGeneration,enabled,visible,ended:matchEnded,
            ...(ingameHudVisible ? {ingameHudVisible:true} : until ? {terminalUntil:until} : {})};
        const key = JSON.stringify(state);
        if (key === lastMinimapState && now-lastMinimapStateAt < 250) return;
        lastMinimapState = key;
        lastMinimapStateAt = now;
        logTelemetry({version:1,kind:'minimap-state',stream:session,sampledAt:now,...state});
    }

    function sample() {
        if (!root.IsValid()) return;
        try {
            const now = Date.now();
            let minimap = activeMinimap(now);
            const hud = activeHud(minimap);
            if (previousHud && previousHud !== hud) {
                // New live HUD tree: force a new selection and roster even if the
                // previous tree belonged to an identically named player.
                previousPlayer = selectedPlayer = '';
                selectedSide = null;
                selectedDetails = {};
                lastRoster = 0;
            }
            // MatchEnd is Valve's native CitadelHudMatchEnd panel. MatchFinished
            // is the stock terminal-state class, not a clock heuristic. Retain
            // the terminal state over transient class loss on the MVP screen.
            const end = hud.FindChildTraverse('MatchEnd');
            const finished = validPanel(end) && end.paneltype === 'CitadelHudMatchEnd' &&
                visibleMap(end) && end.BHasClass('ShowMatchEnd') && end.BHasClass('MatchFinished');
            const team1Victory = finished && end.BHasClass('Team1Victory');
            const team2Victory = finished && end.BHasClass('Team2Victory');
            const winner = team1Victory !== team2Victory ? (team1Victory ? 2 : 3) : null;
            const observedIdentity = nativeIdentity(now);
            const target = hud.FindChildTraverse('spectate_target');
            const playerLabel = firstLabel(target, 'playerName');
            let player = labelText(playerLabel) || '';
            const health = hud.FindChildTraverse('health_and_abilities_container');
            const hp = readNumber(firstLabel(health, 'currentHealthLabel'));
            const maxHp = readNumber(firstLabel(health, 'totalHealthLabel'));
            const top = minimap && activeTopBar(minimap, hud) || hud.FindChildTraverse('TopBar');
            const nativeClock = labelText(top?.FindChildTraverse('GameTime'));
            const seconds = clockSeconds(nativeClock);
            const spectator = minimap?.IsValid() && isSpectating(minimap);
            const liveTarget = !!player && hp !== null && maxHp > 0;
            const liveRoster = spectator && !!top && renderedMinimap(minimap) &&
                ['Friendly','Enemy'].every(relation=>doaSpectatorCards(top.FindChildTraverse('Team'+relation)).length>0);
            // Valve reuses the same Hud AND minimap across successive games.
            // The postgame labels may reset briefly, so clock rewind ALONE is
            // not a new game: require a real live spectator target/roster and
            // at least two advancing game-clock seconds with end screen hidden.
            const rewound = matchEnded && !finished && spectator && (liveTarget || liveRoster) &&
                seconds !== null && terminalClock !== null && terminalClock-seconds>=30;
            if (rewound) {
                if (!restartCandidate || seconds<restartCandidate.first)
                    restartCandidate={first:seconds,at:now};
            } else restartCandidate=null;
            const restarted=!!restartCandidate && seconds>=restartCandidate.first+2 &&
                now-restartCandidate.at>=1000;
            if (spectator) {
                const changedTree = matchHud !== hud || matchMap !== minimap;
                const changedId = !!(matchIdentity && observedIdentity && matchIdentity !== observedIdentity);
                // A prior terminal remains owned by its original generation
                // while the next host/debug ID arrives ahead of the new tree.
                if ((!matchLifecycle || changedTree || changedId || restarted) && (!finished || !matchLifecycle)) {
                    const oldEnded=matchEnded;
                    const oldId=matchIdentity;
                    resetMinimapLifecycle();
                    matchEnded = false;
                    matchWinner = null;
                    matchLifecycle += 1;
                    identityPending=oldEnded && !changedId;
                    blockedIdentity=identityPending ? (oldId || observedIdentity) : null;
                    matchIdentity=identityPending ? null : observedIdentity;
                    terminalClock=null;
                    restartCandidate=null;
                    lastEndPacket=0;
                    bossCountdown = null;
                    lastRoster = 0;
                }
                if (!finished || !matchMap) {
                    matchMap = minimap;
                    matchHud = hud;
                }
                if (!matchEnded && !matchIdentity && observedIdentity && !finished &&
                        (!identityPending || observedIdentity!==blockedIdentity)) {
                    matchIdentity=observedIdentity;
                    identityPending=false;
                }
            }
            if (finished && (!matchEnded || matchWinner === null && winner !== null || now-lastEndPacket>=1000)) {
                if (!matchLifecycle && observedIdentity) {
                    matchLifecycle=1;
                    matchIdentity=observedIdentity;
                }
                if (!matchEnded) terminalClock=seconds;
                const changedEnd=!matchEnded || matchWinner===null && winner!==null;
                matchEnded = true;
                if (matchWinner === null) matchWinner = winner;
                bossCountdown = null;
                if (changedEnd) lastRoster = 0;
                lastEndPacket=now;
                // Repeat while the actual end screen is visible, so a bounded
                // console tail read cannot lose the only terminal event.
                logTelemetry({version: 1, kind: 'match-end', stream: session, terminalPlayers:terminalPlayers(top, observedIdentity),
                              sampledAt: now, gameClock:nativeClock, matchEnded: true,
                              finalEvidence:"native-visible-match-end",
                              ...(matchWinner !== null ? {winningSide:matchWinner} : {})});
            }
            previousHud = hud;
            minimap = terminalMinimap(minimap,hud,top,end,now);
            publishMinimapState(minimap,now);
            updateNativeFeed(minimap, top, now);
            updateMidBoss(minimap, top, now);
            updateSpectatorMinimap(ingameHudVisible ? null : minimap, now);
            updateRift(minimap, top, now);
            updateHud(ingameHudVisible ? null : minimap, !!player || nativeHudOptions && minimap?.IsValid() && (isSpectating(minimap) || terminalMapStyles.size > 0), now);
            const spectating = minimap?.IsValid() && isSpectating(minimap);
            // A disappearing target label alone is not a camera change while
            // the native roster still identifies the observed spectator target.
            // If the roster instead identifies a different target, the ordinary
            // bounded camera-switch hold begins immediately.
            const focused = top && spectating ? ['Friendly', 'Enemy'].flatMap((relation, index) =>
                doaSpectatorCards(top.FindChildTraverse('Team' + relation))
                    .filter(card => card.BHasClass?.('SpectatorTarget'))
                    .map(card => ({card, side: index + 2}))) : [];
            const focusedName = focused.length === 1 ? labelText(firstLabel(focused[0].card, 'PlayerName')) : null;
            // spectate_target can omit a literal terminal '<' that PlayerName
            // retains. Require the actual camera marker before using its name.
            const deadCard = !!focusedName && focused[0].card.BHasClass('Dead');
            // Death can remove the in-eye health labels before the director
            // gets a chance to cut. A unique native Dead + SpectatorTarget
            // card is independent proof of the actual observed hero.
            if (!player && deadCard) player=focusedName;
            const confirmedCard = !!player && (focusedName === player || focusedName === player + '<');
            const confirmedDead = confirmedCard && deadCard;
            const side = confirmedCard ? focused[0].side : null;
            if (confirmedCard) player = focusedName;
            const sideChanged = player === selectedPlayer && side !== null && selectedSide !== null && side !== selectedSide;
            const targetChanged = !!focusedName && focusedName !== selectedPlayer;
            const unresolvedTarget = !player && !!selectedPlayer && (!top || focused.length > 0 && !targetChanged);
            if (!unresolvedTarget && (player !== previousPlayer || sideChanged) && (selectedPlayer || !player)) {
                // The spectator name can change before the health and loadout panels settle.
                selectedPlayer = '';
                selectedSide = null;
                publishFrame(top, null, now, !!player || targetChanged);
                if (!player) lastRoster = 0;
            }
            if (top && player && !sideChanged && player === previousPlayer && (hp !== null && maxHp > 0 || confirmedDead)) {
                const switched = player !== selectedPlayer;
                const refreshRoster = !lastRoster || now - lastRoster >= 750;
                if (switched) {
                    selectedPlayer = player;
                    selectedSide = side;
                    selection += 1;
                }
                if (side !== null) selectedSide = side;
                const abilities = hud.FindChildTraverse('hud_signature');
                const items = hud.FindChildTraverse('ActiveAbilitiesMenu');
                const passiveItems = hud.FindChildTraverse('hud_passive_items');
                if (switched || refreshRoster) {
                    selectedDetails = {
                        abilities: visibleLabels(abilities, 16),
                        items: visibleLabels(items, 16),
                    };
                }
                const selected = confirmedDead && !(hp !== null && maxHp > 0) ? {
                    player, side, dead:true,
                } : {
                    player, hp, maxHp, nativeInvestment:confirmedCard?nativeInvestment(focused[0].card,hud):undefined, ...(confirmedDead ? {dead:true} : {}), ...(side !== null ? {side} : {}),
                    regen: labelText(firstLabel(health, 'healthRegenLabel')),
                    bulletShield: visibleLabels(health.FindChildTraverse('BulletShieldNumbers'), 2),
                    techShield: visibleLabels(health.FindChildTraverse('TechShieldNumbers'), 2),
                    abilitySlots: abilitySlots(abilities, 8, true),
                    itemSlots: abilitySlots(items, 8, false, true, true),
                    // Some stock layouts expose passive item artwork in the native
                    // item container before SourceTV has published the entity.
                    // Emit only identified native slots, never infer balance or count.
                    passiveItemSlots: abilitySlots(passiveItems, 12, false, true)
                        .filter(slot => !slot.empty && !slot.key && (slot.name || slot.image)),
                    ...selectedResources(minimap, hud),
                    ...selectedDetails,
                };
                if (!lastRoster || switched) {
                    publishRoster(top, minimap);
                    lastRoster = now;
                }
                publishFrame(top, selected, now, false, hud);
                if (refreshRoster && lastRoster !== now) {
                    publishRoster(top, minimap);
                    lastRoster = now;
                }
            } else if (top && (matchEnded || spectating) && (!lastRoster || now - lastRoster >= 750)) {
                // Roster and player health have independent native lifecycles.
                // A temporarily unavailable health/name label must not stop
                // the team clock, scoreboard or other independent graphics.
                publishRoster(top, minimap);
                lastRoster = now;
            }
            if (!unresolvedTarget) previousPlayer = player;
        } catch (error) {
            previousPlayer = '';
            if (!reportedError) {
                reportedError = true;
                $.Msg('[DOA-PANORAMA] sampler diagnostic: ' + String(error));
            }
            restoreTerminalMap();
            if (appliedMap || hidden.size) restoreHud();
        } finally {
            $.Schedule(sampleInterval, sample);
        }
    }

    $.Schedule(sampleInterval, sample);
})();
