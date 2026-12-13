const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');

const script = ['spectator_slots.js', 'minimap_numbers.js']
    .map(file => fs.readFileSync(path.join(__dirname, '../observer_assist/panorama', file), 'utf8')).join('\n');

function match(mode, streetBrawl = false) {
    let next;
    let observing = true;
    let selected = [];
    let selectedMarkers = [];
    let camera = null;
    let minimapVisible = true;
    let position = {x: 800, y: 400};
    const snapshots = [];
    const labels = new Map();
    const icons = Array.from({length: 12}, () => ({
        paneltype: 'Image',
        style: {opacity: '0.9'},
        IsValid: () => true,
        GetPositionWithinWindow: () => position,
        actuallayoutwidth: 25,
        actuallayoutheight: 20,
    }));
    const cards = icons.map((_, i) => ({
        id: 'TopBarPlayer' + (11 - i),
        paneltype: 'CitadelHudTopBarPlayer',
        BHasClass: c => c === 'SpectatorTarget' && selected.includes(i),
        GetPositionWithinWindow: () => ({x: streetBrawl && i < 6 ? 200 + (5 - i) * 50 : NaN}),
        FindChildrenWithClassTraverse: c => [{text: c + i}],
    }));
    const markers = icons.map((icon, i) => ({
        visible: true,
        IsValid: () => true,
        BHasClass: c => c === 'active' || c === 'player' || c === 'spectate' && selectedMarkers.includes(i),
        GetParent: () => nodes.minimap_persp,
        FindChildTraverse: id => id === 'MainImage' ? icon : null,
    }));
    const nodes = {
        spectate_target: {
            FindChildrenWithClassTraverse: () => camera === null ? [] : [{text: 'PlayerName' + camera}],
        },
        TopBar: {
            FindChildTraverse: id => {
                const children = id === 'TeamFriendly' ? cards.slice(0, 6) : cards.slice(6);
                return {FindChildTraverse: name => name === 'PlayersContainer' ? {
                    GetChildCount: () => children.length,
                    GetChild: index => children[index],
                } : null};
            },
        },
        minimap_persp: {
            get visible() { return minimapVisible; },
            BHasClass: c => c === 'TeamSpectator' && observing || c === 'gamemode_streetbrawl' && streetBrawl,
            GetParent: () => null,
            FindChildrenWithClassTraverse: () => markers.slice().reverse(),
        },
    };
    let stock = false;
    const root = {IsValid: () => true, FindChildTraverse: id => nodes[id],
        GetAttributeString: (key, fallback) => key === 'doa_ingame_hud' && stock ? '1' : fallback,
        GetPositionWithinWindow: () => ({x: 0, y: 0}), actuallayoutwidth: 500, actuallayoutheight: 250};
    vm.runInNewContext(script.replace("const mode = 'off';", `const mode = '${mode}';`), {$: {
        GetContextPanel: () => root,
        Schedule: (_, callback) => { next = callback; },
        Msg: message => {
            const prefix = '[DOA-MINIMAP-LOCAL] ';
            if (message.startsWith(prefix)) snapshots.push(JSON.parse(message.slice(prefix.length)));
        },
        CreatePanel: (type, marker) => {
            if (type === 'Panel') return {style: {}, GetPositionWithinWindow: () => [998, 498]};
            const label = {
                style: {},
                IsValid: () => true,
                DeleteAsync: () => labels.delete(marker),
            };
            labels.set(marker, label);
            return label;
        },
    }});
    return {
        select(cards, markers, cameraTarget = cards[0]) {
            selected = cards;
            selectedMarkers = markers;
            camera = cameraTarget ?? null;
        },
        observe(enabled) { observing = enabled; },
        stock(enabled) { stock = enabled; },
        visible(i) { return labels.get(markers[i])?.visible; },
        showMinimap(visible) { minimapVisible = visible; },
        moveMarker(nextPosition) { position = nextPosition; },
        frame() { if (next) next(); },
        key(i) { return labels.get(markers[i])?.text; },
        icons,
        snapshots,
    };
}

test('native HUD restores the portrait and preserves the learned numeric slot', () => {
    const g = match('replace');
    g.select([4], [3]); g.frame(); g.frame();
    assert.equal(g.icons[3].style.opacity, '0.0');
    g.select([], []); g.stock(true); g.frame();
    assert.equal(g.visible(3), false);
    assert.equal(g.icons[3].style.opacity, '0.9');
    g.stock(false); g.frame();
    assert.equal(g.key(3), '5');
    assert.equal(g.visible(3), true);
    assert.equal(g.icons[3].style.opacity, '0.0');
});

test('learns native team slots without layout coordinates and retains the markers in free camera', () => {
    const game = match('overlay');
    const keys = '1234567890-=';
    for (const [i, key] of [...keys].entries()) {
        const marker = (i * 5 + 3) % 12;
        game.select([i], [marker]);
        game.frame();
        assert.equal(game.key(marker), undefined);
        game.frame();
        assert.equal(game.key(marker), key);
        assert.equal(game.icons[marker].style.opacity, '0.9');
    }
    game.select([], []);
    game.frame();
    assert.equal(game.key(3), '1');
});

test('hides only a matched icon and restores it on conflicting selections and spectator exit', () => {
    const game = match('replace');
    game.select([3, 4], [1]);
    game.frame();
    game.frame();
    assert.equal(game.key(1), undefined);
    game.select([3], [1], 4);
    game.frame();
    game.frame();
    assert.equal(game.key(1), undefined);
    game.select([3], [1]);
    game.frame();
    game.frame();
    assert.equal(game.key(1), '4');
    assert.equal(game.icons[1].style.opacity, '0.0');
    game.select([3], [5]);
    game.frame();
    game.frame();
    assert.equal(game.key(1), undefined);
    assert.equal(game.icons[1].style.opacity, '0.9');
    assert.equal(game.key(5), '4');
    game.observe(false);
    game.frame();
    assert.equal(game.key(5), undefined);
    assert.equal(game.icons[5].style.opacity, '0.9');
});

test('does not start or replace the portrait when disabled', () => {
    const game = match('off');
    game.select([3], [1]);
    game.frame();
    game.frame();
    assert.equal(game.key(1), undefined);
    assert.equal(game.icons[1].style.opacity, '0.9');
});

test('uses the native reversed order for the left team in Street Brawl', () => {
    const game = match('overlay', true);
    game.select([0], [1]);
    game.frame();
    game.frame();
    assert.equal(game.key(1), '1');
    game.select([5], [2]);
    game.frame();
    game.frame();
    assert.equal(game.key(2), '6');
    game.select([6], [3]);
    game.frame();
    game.frame();
    assert.equal(game.key(3), '7');
});

test('local mode samples moving markers in viewport units without drawing labels or hiding portraits', () => {
    const game = match('local');
    game.select([6], [1]);
    game.frame();
    game.frame();
    assert.deepEqual(game.snapshots.at(-1)?.markers, [['7', 1, 8250, 8400, 500, 800]]);
    assert.equal(game.key(1), undefined);
    assert.equal(game.icons[1].style.opacity, '0.9');

    game.moveMarker({x: 780, y: 400});
    game.frame();
    assert.deepEqual(game.snapshots.at(-1)?.markers, [['7', 1, 8050, 8400, 500, 800]]);

    game.showMinimap(false);
    game.frame();
    assert.deepEqual(game.snapshots.at(-1)?.markers, []);
});
