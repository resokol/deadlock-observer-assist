const assert = require('node:assert/strict');
const fs = require('node:fs');
const test = require('node:test');
const vm = require('node:vm');

const path = require('node:path');
const script = ['spectator_slots.js', 'health_sampler.js']
    .map(file => fs.readFileSync(path.join(__dirname, '../observer_assist/panorama', file), 'utf8')).join('\n');

function collectRoster(teamRows) {
    const teams = teamRows.map(rows => {
        const cards = rows.map(([name, x], index) => ({
                id: 'TopBarPlayer' + index,
                paneltype: 'CitadelHudTopBarPlayer',
                GetPositionWithinWindow: () => ({ x, y: 20 }),
                IsValid: () => true,
                FindChildTraverse: () => null,
                FindChildrenWithClassTraverse: key => key === 'PlayerName' ? [{text: name}] : [],
        }));
        return {
            FindChildTraverse: id => id === 'PlayersContainer' ? {
                GetChildCount: () => cards.length,
                GetChild: index => cards[index],
            } : null,
        };
    });
    const labels = values => ({
        IsValid: () => true,
        FindChildrenWithClassTraverse: key => values[key] ? [{ text: values[key] }] : [],
        FindChildTraverse: () => null,
    });
    const top = {
        ...labels({}),
        FindChildTraverse: id => ({ TeamFriendly: teams[0], TeamEnemy: teams[1] })[id],
    };
    const panels = {
        TopBar: top,
        spectate_target: labels({ playerName: 'A' }),
        health_and_abilities_container: labels({ currentHealthLabel: '100', totalHealthLabel: '100' }),
    };
    const messages = [];
    let next;
    vm.runInNewContext(script, { $: {
        GetContextPanel: () => ({
            IsValid: () => true,
            FindChildTraverse: id => panels[id],
        }),
        Schedule: (_, sample) => { next = sample; },
        Msg: line => messages.push(line),
    } });
    next();
    next();
    const parts = messages.filter(line => line.startsWith('[DOA-TELEMETRY-PART] '))
        .map(line => JSON.parse(line.slice('[DOA-TELEMETRY-PART] '.length)));
    const roster = JSON.parse(parts.filter(part => part.sequence === 1).map(part => part.part).join(''));
    return roster.teams.map(team => team.players.map(player => player.name));
}

test('matches camera-slot order when the native portraits have a different visual order', () => {
    assert.deepEqual(collectRoster([
        [['A', 30], ['C', 90], ['B', 60]],
        [['F', 220], ['D', 160], ['E', 190]],
    ]), [['A', 'C', 'B'], ['F', 'D', 'E']]);
});

test('keeps native slot order before Panorama positions the portraits', () => {
    assert.deepEqual(collectRoster([
        [['A', 0], ['C', 0], ['B', 0]],
        [['F', 220], ['D', undefined], ['E', 190]],
    ]), [['A', 'C', 'B'], ['F', 'D', 'E']]);
});
