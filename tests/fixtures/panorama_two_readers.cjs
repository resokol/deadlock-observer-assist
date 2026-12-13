// Run a built sampler through a final and two in-progress browser broadcasts.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const [directory, entryFile, sessionFile, identity] = process.argv.slice(2);
const explicit = identity === 'explicit';

function panel(id, type = 'Panel', tags = [], children = []) {
    const classes = new Set(tags);
    const value = {
        id, paneltype: type, classes, children, style: {}, visible: true,
        IsValid: () => true, BHasClass: name => classes.has(name),
        GetParent: () => value.parent, GetChildCount: () => children.length,
        GetChild: index => children[index],
        FindChildTraverse: name => children.map(child =>
            child.id === name ? child : child.FindChildTraverse(name)).find(Boolean),
        FindChildrenWithClassTraverse: name => children.flatMap(child =>
            [...(child.BHasClass(name) ? [child] : []), ...child.FindChildrenWithClassTraverse(name)]),
        GetPositionWithinWindow: () => ({x: 0, y: 0}), actuallayoutwidth: 40, actuallayoutheight: 30,
    };
    for (const child of children) child.parent = value;
    return value;
}

const slots = [];
const teams = ['Friendly', 'Enemy'].map((side, sideIndex) => {
    const cards = Array.from({length: 6}, (_, slot) => {
        const staleObjective = panel('ObjectiveValue','Label',['objDamageLabel']);
        staleObjective.text='0';
        const card = panel('TopBarPlayer' + slot, 'CitadelHudTopBarPlayer', [], [staleObjective]);
        card.variables = {
            '{s:player_name}': 'Player ' + (sideIndex * 6 + slot + 1), '{s:hero_name}': 'Ivy', '{s:gold}': slot === 0 ? '12,345' : '25k',
            '{i:kills}': String(3 + slot), '{i:deaths}': '0', '{i:assists}': String(sideIndex + 1),
            '{i:objective_damage}': String(100 * slot),
        };
        slots.push(card);
        return card;
    });
    return panel('Team' + side, 'Panel', [], [panel('PlayersContainer', 'Panel', [], cards)]);
});
slots[0].classes.add('SpectatorTarget');
const resource = panel('resource_available', 'Label');
resource.text = '47 / 100';
const meter = panel('ability_resource', 'Panel', [], [panel('rage','Panel',['resource_container','rage'],[resource])]);
const clock = panel('GameTime', 'Label');
clock.text = '24:17';
const debug = panel('ClientServerDebugStats', 'Label');
debug.text = explicit ? 'Match ID 150779937' : '';
const top = panel('TopBar', 'CitadelHudTopBar', [], [clock, ...teams]);
const map = panel('minimap_persp', 'Panel', ['TeamSpectator'], [
    panel('minimap_container', 'Panel', [], [panel('hud_minimap')]),
]);
const end = panel('MatchEnd', 'CitadelHudMatchEnd');
const root = panel('Hud', 'Panel', ['TeamSpectator'], [top, map, debug, end, meter]);
const callbacks = [];
const messages = [];
let now = Date.now() - 4000;
let loadedSessions = 0;

function execute(file, context) {
    const api = {
        GetContextPanel: () => context, Schedule: (_, cb) => callbacks.push(cb),
        Msg: text => messages.push(text), Localize: (key, row) => row.variables?.[key] || key,
        CreatePanel(type, parent, name) {
            const child = panel(name, type);
            child.parent = parent;
            child.DeleteAsync = () => {};
            child.BLoadLayout = url => {
                assert.equal(url, 'file://{resources}/layout/dhm_external_session.xml');
                if (sessionFile === '-') return false;
                loadedSessions++;
                execute(sessionFile, child);
                return true;
            };
            return child;
        },
    };
    vm.runInNewContext(fs.readFileSync(file, 'utf8'), {Date: {now: () => now}, $: api});
}

function tick() {
    now += 750;
    for (const callback of callbacks.splice(0)) callback();
}

function save(step) {
    const diagnostics = messages.filter(line => line.includes('sampler diagnostic'));
    assert.deepEqual(diagnostics, []);
    fs.writeFileSync(path.join(directory, step + '.log'), messages.splice(0).join('\n') + '\n');
}

execute(entryFile, root);
assert.equal(loadedSessions, sessionFile === '-' ? 0 : 1);
tick(); tick(); tick(); save('live');
end.classes.add('ShowMatchEnd'); end.classes.add('MatchFinished');
tick(); save('end');
end.classes.add(explicit ? 'Team1Victory' : 'Team2Victory');
tick(); save('winner');
end.classes.clear();
meter.visible = false;
slots[0].classes.delete('SpectatorTarget');
if (explicit) debug.text = 'Match ID 150779938';
slots[0].variables['{s:player_name}'] = 'Next player';
clock.text = '00:01'; tick(); tick();
clock.text = '00:04'; tick(); tick(); save('next');
// Leave via the match browser before the second game ends. No new HUD
// panels or terminal event, and in HUD-only mode no ID within the sampler.
if (explicit) debug.text = 'Match ID 150779939';
slots.forEach((card, i) => {card.variables['{s:player_name}'] = 'Browser ' + (i + 1);});
clock.text = '18:39'; tick(); tick(); save('browser');
