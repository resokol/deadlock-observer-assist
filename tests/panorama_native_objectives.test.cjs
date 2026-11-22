const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');

const read = row => {
    const filename = path.join(__dirname, '../observer_assist/panorama/native_objectives.js');
    return JSON.parse(vm.runInNewContext(fs.readFileSync(filename, 'utf8') +
        '\nJSON.stringify(doaReadNativeObjectiveRow(row))', { row }));
};

function panel(paneltype, classes, children = [], props = {}) {
    return {
        paneltype,
        IsValid: () => true,
        BHasClass: name => classes.includes(name),
        descendants: () => children.flatMap(child => [child, ...child.descendants()]),
        FindChildrenWithClassTraverse(name) {
            return this.descendants().filter(child => child.BHasClass(name));
        },
        FindChildTraverse(id) { return this.descendants().find(child => child.id === id); },
        ...props,
    };
}

function feedRow(classes, { actor, target, gold, victimGold, paneltype = 'CitadelHudInfoFeed' } = {}) {
    function section(id, info, player, value) {
        const labels = [panel('Label', [info, 'personaName'], [], { text: player?.name })];
        if (value !== undefined) {
            labels.push(panel('Panel', ['gold'], [panel('Label', ['gold'], [], { text: value })]));
        }
        return panel('Panel', player?.classes ?? [], labels, { id });
    }
    return panel(paneltype, classes, [
        section('KillerContainer', 'killerInfo', actor, gold),
        section('VictimContainer', 'victimInfo', target, victimGold),
    ]);
}

test('reads exact displayed souls only from the killer award on a player kill', () => {
    const actor = { name: ' Amber observer ', classes: ['team_1'] };
    const target = { name: 'Sapphire observer', classes: ['team_2'] };
    const row = feedRow(['enemyDied', 'hasGold'], { actor, target, gold: '1\u202f245', victimGold: '999' });
    assert.deepEqual(read(row), {
        kind: 'kill', actor: 'Amber observer', actorSide: 2,
        target: 'Sapphire observer', targetSide: 3, souls: 1245,
    });

    assert.equal(read(feedRow(['enemyDied'], { actor, target, gold: '42' })).souls, null);
    assert.equal(read(feedRow(['enemyDied', 'hasGold'], { actor, target, gold: '1.2k' })).souls, null);
    assert.equal(read(feedRow(['enemyDied', 'hasGold'], { actor, target, victimGold: '82' })).souls, null);
});

test('reads Urn rows with and without an explicitly reported actor', () => {
    const actor = { name: 'Проводник', classes: ['team_2'] };
    const pickup = feedRow(['IdolPickedUp'], { actor, target: { name: 'Spirit Urn' } });
    const delivery = feedRow(['IdolReturned', 'hasGold'], { actor, gold: '0' });
    const teamDelivery = feedRow(['IdolReturned', 'noKiller', 'hasGold'], {
        actor, gold: '500', target: { name: 'Amber delivered the Spirit Urn', classes: ['team_1'] },
    });

    assert.deepEqual(read(pickup), {
        kind: 'urnPickup', actor: 'Проводник', actorSide: 3, target: null, targetSide: null, souls: null,
    });
    assert.deepEqual(read(delivery), {
        kind: 'urnDelivery', actor: 'Проводник', actorSide: 3, target: null, targetSide: null, souls: 0,
    });
    assert.deepEqual(read(teamDelivery), {
        kind: 'urnDelivery', actor: null, actorSide: null, target: null, targetSide: null, souls: null,
    });
});

test('excludes non-player rows and keeps unreported actor and team unknown', () => {
    assert.equal(read(feedRow(['bossDied', 'hasGold'], { gold: '500' })), null);
    assert.equal(read(feedRow(['SoulBagPickup', 'hasGold'], { gold: '500' })), null);
    assert.equal(read(feedRow(['enemyDied'], { paneltype: 'CitadelHudBossKilled' })), null);
    const worldKill = feedRow(['teammateDied', 'noKiller'], {
        actor: { name: '{s:killer_name}', classes: ['team_1'] },
        target: { name: 'Confirmed player', classes: ['team_1', 'team_2'] },
    });
    assert.deepEqual(read(worldKill), {
        kind: 'kill', actor: null, actorSide: null, target: 'Confirmed player', targetSide: null, souls: null,
    });
});
