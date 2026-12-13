const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');

const script = fs.readFileSync(path.join(__dirname, '../observer_assist/panorama/health_sampler.js'), 'utf8')
    .replace('const wantsMinimapOnly = false;', 'const wantsMinimapOnly = true;');

function panel(id, children = []) {
    let valid = true;
    let opacity = '';
    const result = {
        id, IsValid: () => valid,
        style: {
            get opacity() { return opacity; },
            set opacity(value) {
                if (value === '') throw new Error('Failed to parse style value for opacity');
                opacity = value;
            },
        },
        ClearPropertyFromCode(name) {
            assert.equal(name, 'opacity');
            opacity = '';
        },
        invalidate() { valid = false; },
        add(child) { children.push(child); child.GetParent = () => result; },
        replace(old, child) {
            children[children.indexOf(old)] = child;
            child.GetParent = () => result;
            old.invalidate();
        },
        GetChildCount: () => children.length, GetChild: index => children[index],
        FindChildTraverse(id) {
            for (const child of children) {
                if (child.id === id) return child;
                const found = child.FindChildTraverse(id);
                if (found) return found;
            }
            return null;
        },
    };
    for (const child of children) child.GetParent = () => result;
    return result;
}

function spectatorHud(pauseChildren, config = {}) {
    let now = 1000;
    const map = panel('minimap_persp');
    const pregamePause = panel('PausedGameContainer');
    const pregame = panel('PregameCountdown', [pregamePause]);
    const pauseParent = panel('PausedInfo', pauseChildren);
    const mainSibling = panel('NormalHUD');
    const crosshair = panel('crosshair', [panel('HeroReticle')]);
    const alive = panel('gameplay_hud_alive', [crosshair, panel('StatusEffects')]);
    let observedName = 'Observer';
    const target = panel('spectate_target');
    target.FindChildrenWithClassTraverse = () => [{text: observedName}];
    // The stock HudCore lists PregameCountdown before PausedInfo.
    const root = panel('WindowRoot', [panel('Hud', [panel('HudCore', [
        panel('Gameplay', [map, mainSibling, alive]), pregame, pauseParent, target,
    ])])]);
    let tick;
    const hud = root.FindChildTraverse('Hud');
    hud.FindChildrenWithClassTraverse = name => {
        function collect(parent) {
            return Array.from({length: parent.GetChildCount()}, (_, i) => parent.GetChild(i))
                .flatMap(child => [...(child.className === name ? [child] : []), ...collect(child)]);
        }
        return collect(hud);
    };
    const snapshots = [], attributes = new Map(), bindings = [], diagnostics = [];
    let menu = false, spectating = false;
    root.SetAttributeString = (k, v) => attributes.set(k, v);
    root.GetAttributeString = (k, d) => attributes.get(k) ?? d;
    root.BHasClass = c => menu && c === 'InEscapeMenu';
    map.BHasClass = c => spectating && c === 'TeamSpectator';
    const code = config.key ? fs.readFileSync(path.join(__dirname, '../observer_assist/panorama/native_hud_elements.js'), 'utf8') +
        '\n' + script.replace('const nativeHudOptions = null;', 'const nativeHudOptions = ' +
            JSON.stringify({ingameHudKey:config.key, elements:{}}) + ';') : script;
    vm.runInNewContext(code, {Date: {now: () => now}, $: {
        GetContextPanel: () => root,
        Schedule: (_, next) => { tick = next; },
        RegisterKeyBind: (...args) => { if (config.failed) return false; bindings.push(args); },
        Msg: message => {
            if (message.includes('diagnostic') || message.includes('key unavailable')) diagnostics.push(message);
            const prefix = '[DOA-TELEMETRY-PART] ';
            if (message.startsWith(prefix)) {
                const packet = JSON.parse(message.slice(prefix.length));
                if (packet.total === 1) snapshots.push(JSON.parse(packet.part));
            }
        },
    }});
    return {hud, map, pauseParent, pregame, mainSibling, crosshair, alive, bindings, diagnostics,
        state: () => snapshots.filter(p => p.kind === 'minimap-state').at(-1),
        spectate: value => { spectating = value; }, menu: value => { menu = value; },
        tick: () => {
        now += 250;
        const next = tick;
        tick = undefined;
        next();
    }, leave: () => { observedName = ''; }, enter: () => { observedName = 'Next match'; }};
}

test('Num 0 restores the original panels and returns to broadcast without changing camera', () => {
    const g = spectatorHud([], {key:'key_pad_0'});
    g.mainSibling.style.opacity = '0.72';
    g.tick();
    assert.equal(g.bindings.length, 0);
    g.spectate(true);
    g.tick();
    assert.deepEqual(g.diagnostics, []);
    assert.equal(g.bindings.length, 1);
    const [context, key, press] = g.bindings[0];
    assert.equal(context, '');
    assert.equal(key, 'key_pad_0');
    assert.equal(g.mainSibling.style.opacity, '0.0');
    g.menu(true); press(); g.tick();
    assert.equal(g.state().ingameHudVisible, undefined);
    g.menu(false); press(); press(); g.tick();
    assert.equal(g.state().ingameHudVisible, true);
    assert.equal(g.mainSibling.style.opacity, '0.72');
    assert.equal(g.crosshair.style.opacity, '');
    g.enter(); g.tick();
    assert.equal(g.state().ingameHudVisible, true);
    press(); g.tick();
    assert.equal(g.mainSibling.style.opacity, '0.0');
    assert.equal(g.state().ingameHudVisible, undefined);
    press(); g.tick();
    const end = panel('MatchEnd');
    end.paneltype = 'CitadelHudMatchEnd';
    end.BHasClass = c => ['ShowMatchEnd','MatchFinished','Team1Victory'].includes(c);
    g.hud.add(end); g.tick();
    assert.equal(g.state().ended, true);
    assert.equal(g.state().ingameHudVisible, undefined);
    assert.equal(g.bindings.length, 1);
    assert.deepEqual(g.diagnostics, []);
});

test('missing or unavailable game key leaves the existing broadcast mask active', () => {
    for (const config of [{}, {key:'key_f9',failed:true}]) {
        const g = spectatorHud([], config);
        g.spectate(true); g.tick(); g.tick();
        assert.equal(g.bindings.length, 0);
        assert.equal(g.diagnostics.length, config.failed ? 1 : 0);
        assert.equal(g.mainSibling.style.opacity, '0.0');
        assert.equal(g.state().ingameHudVisible, undefined);
    }
});

test('keeps the actual match pause and minimap with the stock duplicate countdown ID', () => {
    const nativePause = panel('PausedGameContainer');
    const other = panel('CantPauseContainer');
    const {map, pauseParent, pregame, mainSibling, tick, leave, enter} = spectatorHud([nativePause, other]);
    other.style.opacity = '0.4';
    tick();
    assert.equal(map.style.opacity, '');
    assert.equal(nativePause.style.opacity, '');
    assert.equal(pauseParent.style.opacity, '');
    assert.equal(pregame.style.opacity, '0.0');
    assert.equal(other.style.opacity, '0.0');
    assert.equal(mainSibling.style.opacity, '0.0');
    leave();
    tick();
    assert.equal(pregame.style.opacity, '');
    assert.equal(other.style.opacity, '0.4');
    assert.equal(mainSibling.style.opacity, '');
    enter();
    tick();
    assert.equal(mainSibling.style.opacity, '0.0', 'the following match still has a working sampler');
});

test('keeps the native pause visible when Panorama attaches or recreates its panel', () => {
    const {pauseParent, pregame, tick} = spectatorHud([]);
    tick();
    assert.equal(pauseParent.style.opacity, '0.0');
    assert.equal(pregame.style.opacity, '0.0');

    const native = panel('PausedGameContainer');
    const message = panel('CantPauseContainer');
    pauseParent.add(native);
    pauseParent.add(message);
    tick();
    assert.equal(pauseParent.style.opacity, '');
    assert.equal(native.style.opacity, '');
    assert.equal(message.style.opacity, '0.0');

    const rebuilt = panel('PausedGameContainer');
    pauseParent.replace(native, rebuilt);
    tick();
    assert.equal(rebuilt.style.opacity, '');
    assert.equal(message.style.opacity, '0.0');
});

test('replacement HUD keeps native hero reticle, including a rebuilt reticle, while masking its siblings', () => {
    const {crosshair, alive, tick, leave} = spectatorHud([]);
    tick();
    assert.equal(alive.style.opacity, '');
    assert.equal(crosshair.style.opacity, '');
    assert.equal(crosshair.GetChild(0).style.opacity, '');
    assert.equal(alive.GetChild(1).style.opacity, '0.0');
    const next = panel('crosshair', [panel('HeroScope')]);
    alive.replace(crosshair, next);
    tick();
    assert.equal(next.style.opacity, '');
    assert.equal(next.GetChild(0).style.opacity, '');
    leave();
    tick();
    assert.equal(alive.GetChild(1).style.opacity, '');
});


test('a late stock map inside a previously masked sibling appears even when the first spectator map stays valid', () => {
    const {map, mainSibling, tick} = spectatorHud([]);
    tick();
    assert.equal(mainSibling.style.opacity, '0.0');
    const renderer = panel('hud_minimap');
    renderer.className = 'HudMinimap';
    const newMap = panel('minimap_persp', [renderer]);
    const otherWidget = panel('UnrelatedWidget');
    mainSibling.add(newMap);
    mainSibling.add(otherWidget);
    tick();
    assert.equal(map.style.opacity, '');
    assert.equal(mainSibling.style.opacity, '', 'the new map must not inherit the sampler mask');
    assert.equal(newMap.style.opacity, '');
    assert.equal(renderer.style.opacity, '');
    assert.equal(otherWidget.style.opacity, '0.0');
});


test('leaves Escape, settings, and quit confirmation under stock control throughout a managed observer session', () => {
    const {hud, mainSibling, tick} = spectatorHud([]);
    const menu = panel('EscapeMenu', ['settings', 'disconnect', 'quit', 'EscapeButton'].map(id => panel(id)));
    menu.paneltype = 'CitadelHudEscapeMenu';
    const dialogs = panel('PopupManager');
    dialogs.paneltype = 'PopupManager';
    const context = panel('ContextMenuManager');
    context.paneltype = 'CitadelContextMenuManager';
    const tooltips = panel('TooltipManager');
    tooltips.paneltype = 'CitadelTooltipManager';
    for (const layer of [menu, dialogs, context, tooltips]) hud.add(layer);
    tick();
    // In the stock CSS a closed menu has opacity 0; ShowEscapeMenu raises it,
    // SettingsOpen hides it behind the popup. An inline 0 breaks this cascade.
    assert.equal(menu.style.opacity, '');
    for (const id of ['settings', 'disconnect', 'quit', 'EscapeButton']) {
        assert.equal(menu.FindChildTraverse(id).style.opacity, '');
    }
    const confirmation = panel('Confirmation');
    dialogs.add(confirmation);
    tick();
    for (const layer of [dialogs, confirmation, context, tooltips]) assert.equal(layer.style.opacity, '');
    assert.equal(mainSibling.style.opacity, '0.0', 'ordinary observer masking continues');
    const next = panel('PopupManager', [panel('Settings')]);
    next.paneltype = 'PopupManager';
    hud.replace(dialogs, next);
    tick();
    assert.equal(next.style.opacity, '');
    assert.equal(next.FindChildTraverse('Settings').style.opacity, '');
});

test('retained old camera cannot mask a new in-eye reticle branch', () => {
    const {hud, crosshair, tick, leave} = spectatorHud([]);
    const branch = panel('new-camera');
    hud.add(branch);
    tick();
    assert.equal(branch.style.opacity, '0.0');
    for (let i=0; i<12; ++i) {
        const gun = panel('gun', [panel('Dot'), panel('GunGrosshair'), panel('ammo_panel')]);
        gun.className = 'ability_element_gun';
        const scope = panel('crosshair', [gun, panel('stamina')]);
        branch.add(scope);
        tick();
        assert.equal(crosshair.IsValid(), true);
        for (const p of [branch, scope, gun, gun.GetChild(0), gun.GetChild(1), gun.GetChild(2)])
            assert.equal(p.style.opacity, '', p.id);
    }
    const loading = panel('gameplay_hud_alive', [panel('crosshair')]);
    const gameplay = panel('Gameplay', [loading]);
    gameplay.className = 'gameplay_hud';
    hud.add(gameplay);
    tick();
    for (const p of [gameplay, loading, loading.GetChild(0)]) assert.equal(p.style.opacity, '', p.id);
    // The game can attach the new prefab before assigning its stock ID.
    const orphan = panel('Gun', [panel('Dot'), panel('GunGrosshair')]);
    orphan.className = 'ability_element_gun';
    const owner = panel('new-scope', [orphan, panel('Ammo')]);
    owner.paneltype = 'Citadel_AbilityHUDPanels';
    hud.add(owner);
    tick();
    for (const p of [owner, orphan, ...[0,1].map(n=>orphan.GetChild(n))]) assert.equal(p.style.opacity, '', p.id);
    leave();
    tick();
    assert.equal(branch.style.opacity, '');
});
