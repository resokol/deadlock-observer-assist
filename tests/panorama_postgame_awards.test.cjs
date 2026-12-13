const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const script = fs.readFileSync(path.resolve(__dirname, '../observer_assist/panorama/postgame_awards.js'), 'utf8');
const mid = '153717662';

function panel(id, classes = [], children = [], props = {}) {
    const all = () => children.flatMap(child => [child, ...child.descendants()]);
    const value = {
        id, visible: true, paneltype: 'Panel', ...props,
        Children: () => children, descendants: all, BHasClass: cls => classes.includes(cls),
        FindChildTraverse: target => all().find(child => child.id === target),
        FindChildrenWithClassTraverse: cls => all().filter(child => child.BHasClass(cls)),
        IsValid: () => true,
    };
    for (const child of children) child.GetParent = () => value;
    return value;
}
const label = (id, text) => panel(id, [], [], {text});
const entry = (rank, name) => panel('', ['Player', 'MVP_Rank' + rank],
    [panel('', ['PlayerRow'], [label('PlayerName', name)])], {'{i:hero_id}': '65'});
const board = (rows, id = 'ScoreboardScreen') => panel(id, ['PostGameScreen'], [label('MatchID', mid), ...rows]);
const trophy = name => panel('', ['PostGameScreen'], [
    label('MatchID', 'Матч № ' + mid), panel('HonorableMentions', [], [entry(2, 'empty dreams')]),
    panel('', ['MVPDetails', 'Player'], [panel('MVPPlayerName', [], [label('', name)])]),
], {paneltype: 'CitadelPostGameProgressMVP'});

function sampler(...screens) {
    const root = panel('overlay'), sent = [];
    panel('tree', [], [root, ...screens]);
    let tick;
    const $ = {
        GetContextPanel: () => root, Schedule: (seconds, fn) => { tick = fn; },
        Localize: (token, node) => node[token] ?? token,
        Msg: line => sent.push(JSON.parse(line.split('[DOA-POSTGAME-MVP] ')[1])),
    };
    vm.runInNewContext(script, {$});
    return (count = 2) => {
        for (let i = 0; i < count; i++) tick();
        return sent;
    };
}

test('standalone MVP page publishes only the stable trophy name and the ID on that page', () => {
    const page = trophy('empty dreams');
    const tick = sampler(page);
    assert.deepEqual(tick(1), []);
    page.FindChildTraverse('MVPPlayerName').Children()[0].text = 'sanya_sniper';
    assert.deepEqual(tick(1), []);
    const [result] = tick(1);
    assert.deepEqual(result, {name: 'sanya_sniper', matchId: mid, sampledAt: result.sampledAt, version: 1});
    assert.equal(tick(9).length, 2);
    assert.deepEqual(sampler(trophy(''))(), []);
});

test('native team or scoreboard rows require the trophy class and never select the SVP', () => {
    for (const id of ['Team1Screen', 'Team2Screen', 'ScoreboardScreen']) {
        const second = entry(2, 'empty dreams'), third = entry(3, 'other');
        assert.deepEqual(sampler(board([second, third], id))(), []);
        const first = entry(1, 'sanya_sniper');
        const page = board([second, first, third], id);
        const [result] = sampler(page)();
        assert.equal(result.name, 'sanya_sniper');
        assert.equal(result.heroId, 65);
        first.BHasClass = cls => ['Player', 'MVP_Rank1', 'MVP_Rank3'].includes(cls);
        assert.deepEqual(sampler(page)(), []);
    }
});

test('hidden, ambiguous and unrelated pages are ignored', () => {
    const page = trophy('sanya_sniper');
    page.visible = false;
    assert.deepEqual(sampler(page)(), []);
    page.visible = true;
    const id = page.FindChildTraverse('MatchID');
    for (const text of ['', '0', '1234567', mid + ' / 153717661']) {
        id.text = text;
        assert.deepEqual(sampler(page)(), []);
    }
    id.text = '';
    page['{s:match_id}'] = mid;
    assert.equal(sampler(page)()[0].matchId, mid);
    id.text = '153717660';
    assert.deepEqual(sampler(page)(), []);
    assert.deepEqual(sampler(trophy('a'), board([entry(1, 'b')]))(), []);
    assert.deepEqual(sampler(board([entry(1, 'a'), entry(1, 'b')]))(), []);
    assert.deepEqual(sampler(board([entry(1, 'a')], 'History'))(), []);
});
