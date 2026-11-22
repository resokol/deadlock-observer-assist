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

function spectatorHud(pauseChildren) {
    const map = panel('minimap_persp');
    const pregamePause = panel('PausedGameContainer');
    const pregame = panel('PregameCountdown', [pregamePause]);
    const pauseParent = panel('PausedInfo', pauseChildren);
    const mainSibling = panel('NormalHUD');
    let observedName = 'Observer';
    const target = panel('spectate_target');
    target.FindChildrenWithClassTraverse = () => [{text: observedName}];
    // The stock HudCore lists PregameCountdown before PausedInfo.
    const root = panel('WindowRoot', [panel('Hud', [panel('HudCore', [
        panel('Gameplay', [map, mainSibling]), pregame, pauseParent, target,
    ])])]);
    let tick;
    vm.runInNewContext(script, {$: {
        GetContextPanel: () => root,
        Schedule: (_, next) => { tick = next; },
        Msg: () => {},
    }});
    return {map, pauseParent, pregame, mainSibling, tick: () => {
        const next = tick;
        tick = undefined;
        next();
    }, leave: () => { observedName = ''; }, enter: () => { observedName = 'Next match'; }};
}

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
