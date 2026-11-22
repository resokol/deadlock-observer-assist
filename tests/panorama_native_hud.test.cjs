const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');

const script = path.join(__dirname, '../observer_assist/panorama/native_hud_elements.js');
const resolve = () => vm.runInNewContext(fs.readFileSync(script, 'utf8') + '\n;doaNativeHudPanels;');

function panel(id, children = [], classes = [], paneltype = 'Panel') {
    return {
        id, paneltype, style: {opacity: '0.57'}, IsValid: () => true,
        BHasClass: name => classes.includes(name),
        GetChildCount: () => children.length,
        GetChild: index => children[index],
        FindChildTraverse(target) {
            for (const child of children) {
                if (child.id === target) return child;
                const found = child.FindChildTraverse(target);
                if (found) return found;
            }
            return null;
        },
    };
}

function minimapFixture() {
    const canvas = panel('canvas', [], [], 'UICanvas');
    const images = [1, 2, 3].map(index => panel('', [], ['can_zoom', 'backgroundImage' + index], 'Image'));
    const backgrounds = panel('MinimapBackgroundTest', [...images, canvas]);
    const playerMarker = panel('PlayerMarker', [panel('BackgroundImage'), panel('DoaSpectatorKey')]);
    const riftMarker = panel('RiftMarker', [], ['map_button', 'capture_point']);
    const worldBackdrop = panel('map_render');
    const nativeMap = panel('hud_minimap', [backgrounds, worldBackdrop, playerMarker, riftMarker]);
    const frame = panel('minimap_frame');
    const blur = panel('minimap_blur');
    const map = panel('minimap_persp', [panel('minimap_container', [blur, frame, panel('HudMinimapContainer', [nativeMap])])]);
    return {map, canvas, images, backgrounds, playerMarker, riftMarker, worldBackdrop, frame, blur};
}

test('transparent minimap targets only the verified background layers and decorative frame', () => {
    const state = minimapFixture();
    const unrelated = panel('minimap_frame');
    const hud = panel('Hud', [unrelated, state.map]);
    const result = resolve()(hud, state.map, {minimapBackground: false});
    const expected = [state.frame, state.blur, state.worldBackdrop, ...state.images];
    assert.equal(result.hide.length, expected.length);
    assert(expected.every(target => result.hide.includes(target)));
    assert.equal(result.show.length, 0);
    assert([state.canvas, state.backgrounds, state.playerMarker, state.riftMarker, unrelated, state.map]
        .every(target => !result.hide.includes(target)));
    assert(expected.every(target => target.style.opacity === '0.57'));
});

test('explicit native HUD toggles target exact stock sections and preserve stock pause', () => {
    const state = minimapFixture();
    const pause = panel('PausedInfo', [panel('PausedGameContainer')]);
    const top = panel('TopBar');
    const signature = panel('hud_signature');
    const items = [panel('ActiveAbilitiesMenu'), panel('hud_passive_items'), panel('ModsContainer')];
    const spectator = panel('spectate_bar');
    const announce = panel('CitadelHudGameAnnouncements');
    const hud = panel('Hud', [pause, top, signature, ...items, spectator, announce, state.map]);
    const plan = resolve()(hud, state.map, {elements: {minimap: true, topBar: true, abilities: true,
        items: false, spectatorControls: false, announcements: false, pause: false}});
    assert.deepEqual(new Set(plan.show), new Set([state.map, top, signature]));
    assert.deepEqual(new Set(plan.hide), new Set([...items, spectator, announce]));
    for (const options of [undefined, null, {minimapBackground: true, elements: {topBar: 0}}, {elements: {unknown: false}}]) {
        const untouched = resolve()(hud, state.map, options);
        assert.equal(untouched.show.length + untouched.hide.length, 0);
    }
});
