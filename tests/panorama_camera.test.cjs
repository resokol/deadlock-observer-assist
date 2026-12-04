const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');

const script = ['spectator_slots.js', 'health_sampler.js']
    .map(file => fs.readFileSync(path.join(__dirname, '../observer_assist/panorama', file), 'utf8')).join('\n');

test('clears a changing camera then sends the new player with HP and loadout in the same frame', () => {
    let now = 1000;
    let player = 'A';
    let inEscape = false;
    let hp = '60';
    let signature = 'A ability';
    let item = 'A item';
    let abilityClasses = [];
    let itemClasses = ['NoAbility'];
    let sample;
    let interval;
    const lines = [];
    const labels = values => ({
        IsValid: () => true,
        FindChildrenWithClassTraverse: key => values(key) ? [{text: values(key)}] : [],
        FindChildTraverse: () => null,
    });
    const loadout = (name, classes, binding, cooldown) => {
        const label = {paneltype: 'Label', text: name(), IsValid: () => true};
        const slot = {
            ...labels(key => ({ability_name: name(), cooldown_timer: cooldown})[key]),
            BHasClass: key => classes().includes(key),
            FindChildTraverse: id => id === 'KeyboardLetter' ? {text: binding} : null,
            GetChildCount: () => 1, GetChild: () => label,
        };
        return {
            IsValid: () => true, GetChildCount: () => 1, GetChild: () => slot,
            FindChildrenWithClassTraverse: key => key === 'ability_container' ? [slot] : [],
        };
    };
    const panels = {
        TopBar: labels(() => null),
        spectate_target: labels(key => key === 'playerName' && player),
        health_and_abilities_container: labels(key => ({currentHealthLabel: hp, totalHealthLabel: '100'})[key]),
    };
    vm.runInNewContext(script, {Date: {now: () => now}, $: {
        GetContextPanel: () => ({
            IsValid: () => true,
            BHasClass: c => inEscape && c === 'InEscapeMenu',
            FindChildTraverse: id => id === 'hud_signature' ? loadout(() => signature, () => abilityClasses, '1', '30') :
                id === 'ActiveAbilitiesMenu' ? loadout(() => item, () => itemClasses, 'Z', '89') :
                id === 'hud_passive_items' ? loadout(() => 'Passive ' + player, () => [], null, null) : panels[id],
        }),
        Schedule: (delay, callback) => { interval = delay; sample = callback; },
        Msg: message => lines.push(message),
    }});
    function tick() {
        now += 25;
        lines.length = 0;
        sample();
        const groups = new Map();
        const marker = '[DOA-TELEMETRY-PART] ';
        for (const line of lines.filter(value => value.startsWith(marker))) {
            const packet = JSON.parse(line.slice(marker.length));
            if (!groups.has(packet.sequence)) groups.set(packet.sequence, []);
            groups.get(packet.sequence)[packet.index] = packet.part;
        }
        return [...groups.values()].map(parts => JSON.parse(parts.join(''))).find(packet => packet.kind === 'frame');
    }

    tick();
    const first = tick().selected;
    assert.equal(first.player, 'A');
    assert.equal(first.abilitySlots[0].cooldown, null, 'the native label retains 30 after the cooldown ends');
    assert.equal(first.itemSlots.length, 1);
    assert.equal(first.itemSlots[0].empty, true, 'NoAbility slots explicitly clear stale item identity');
    assert.equal(first.itemSlots[0].cooldown, undefined);
    assert.equal(first.passiveItemSlots[0].name, 'Passive A');
    player = 'B';
    const changing = tick();
    assert.equal(changing?.switching, true);
    assert.equal(changing.selected, null);

    hp = '35';
    signature = 'B ability';
    item = 'B item';
    abilityClasses = ['cooling_down'];
    itemClasses = ['cooling_down'];
    const frame = tick();
    assert.equal(frame.selection, 2);
    assert.equal(frame.selected.player, 'B');
    assert.equal(frame.selected.hp, 35);
    assert.equal(frame.directorReady, true);
    inEscape = true;
    assert.equal(tick().directorReady, false);
    assert.equal(frame.selected.abilitySlots[0].name, signature);
    assert.equal(frame.selected.itemSlots[0].name, item);
    assert.equal(frame.selected.passiveItemSlots[0].name, 'Passive B');
    assert.equal(frame.selected.abilitySlots[0].cooldown, 30);
    assert.equal(frame.selected.itemSlots[0].cooldown, 89);
    assert.equal(frame.selected.abilities[0].text, signature);
    assert.equal(frame.selected.items[0].text, item);
    assert.equal(interval, 0.025);
    itemClasses = ['cooling_down', 'channeling'];
    assert.equal(tick().selected.itemSlots[0].cooldown, null);
});
