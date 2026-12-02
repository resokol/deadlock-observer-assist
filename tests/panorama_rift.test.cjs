const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');

const script = fs.readFileSync(path.join(__dirname, '../observer_assist/panorama/health_sampler.js'), 'utf8');

test('reports the native rift warning, then the verified spawn independently of following a player', () => {
    const prefix = '[DOA-TELEMETRY] ';
    const observed = [];
    let now = 1000;
    let gameClock = '12:13';
    let tick;
    let spectating = true;
    let classes = new Set(['map_button', 'capture_point', 'active']);
    let markerVisible = true;
    const marker = {
        get visible() { return markerVisible; },
        style: {opacity: '0.3', animationName: 'koth_spawn'},
        IsValid: () => true,
        BHasClass: name => classes.has(name),
    };
    const map = {
        IsValid: () => true,
        BHasClass: name => spectating && name === 'TeamSpectator',
        GetParent: () => null,
        FindChildrenWithClassTraverse: name => name === 'capture_point' ? [marker] : [],
    };
    const top = {FindChildTraverse: id => id === 'GameTime' ? {text: gameClock} : null};
    vm.runInNewContext(script, {Date: {now: () => now}, $: {
        GetContextPanel: () => ({IsValid: () => true, FindChildTraverse: id => ({minimap_persp: map, TopBar: top})[id]}),
        Schedule: (_, callback) => { tick = callback; },
        Msg: line => {
            if (!line.startsWith(prefix)) return;
            const packet = JSON.parse(line.slice(prefix.length));
            if (packet.kind === 'rift') observed.push(packet.rift);
        },
    }});
    tick();
    assert.equal(observed.at(-1)?.phase, 'spawned');
    assert.equal(observed.at(-1)?.spawnedAt, null);

    markerVisible = false;
    now += 100;
    tick();
    assert.equal(observed.at(-1), null);

    markerVisible = true;
    classes = new Set(['map_button', 'capture_point', 'active', 'koth_warning']);
    now = 2000;
    tick();
    const warning = observed.at(-1);
    assert.equal(warning.phase, 'warning');
    assert.equal(warning.spawnedAt, null);
    assert.equal(warning.gameClock, '12:13');
    assert.equal(warning.secondsUntil, 20);
    assert.equal(warning.estimated, true);
    assert.equal(marker.style.opacity, '0.0');
    assert.equal(marker.style.animationName, 'none');
    gameClock = '12:14';
    now = 2500;
    tick();
    assert.equal(observed.at(-1).secondsUntil, 19);
    assert.equal(marker.style.opacity, '0.0');
    // A missing game-clock frame must not hide a genuine native warning.
    gameClock = '';
    now += 100;
    tick();
    assert.equal(marker.style.opacity, '0.3');
    gameClock = '12:14';
    now += 100;
    tick();
    assert.equal(marker.style.opacity, '0.0');
    gameClock = '12:18';
    now = 3000;
    tick();
    assert.equal(observed.at(-1).secondsUntil, 15);
    assert.equal(marker.style.opacity, '0.3');
    assert.equal(marker.style.animationName, 'koth_spawn');

    classes.delete('koth_warning');
    now = 3500;
    tick();
    assert.deepEqual(observed.at(-1), {id: warning.id, phase: 'spawned', gameClock: '12:18', spawnedAt: 3500});
    now = 4500;
    tick();
    assert.equal(observed.at(-1).spawnedAt, 3500);

    spectating = false;
    now += 100;
    tick();
    assert.equal(observed.at(-1), null);
    // Joining while an already active warning exists has no reliable start.
    spectating = true;
    classes.add('koth_warning');
    now += 500;
    tick();
    assert.equal(observed.at(-1).phase, 'warning');
    assert.equal(observed.at(-1).secondsUntil, undefined);
    assert.equal(marker.style.opacity, '0.3');
    assert.equal(marker.style.animationName, 'koth_spawn');
});
