const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');

const script = ['spectator_slots.js', 'health_sampler.js']
    .map(file => fs.readFileSync(path.join(__dirname, '../observer_assist/panorama', file), 'utf8')).join('\n');

test('reads native Mid Boss and Rejuvenator feed events and preserves player badges in free camera', () => {
    let now = 1000;
    let tick;
    let entries = [];
    let observing = true;
    let gameClock = '14:37';
    const emitted = [];
    const fragments = new Map();
    function gamePanel(id, classes = [], props = {}) {
        const tags = new Set(classes);
        return { id, tags, IsValid: () => true, BHasClass: name => tags.has(name),
            FindChildTraverse: () => null, FindChildrenWithClassTraverse: () => [], ...props };
    }
    function card(name, id, tags) {
        return gamePanel('TopBarPlayer' + id, tags, {
            paneltype: 'CitadelHudTopBarPlayer',
            FindChildrenWithClassTraverse: key => key === 'PlayerName' ? [{ text: name }] : [],
        });
    }
    function team(...cards) {
        return gamePanel('Team', [], {FindChildTraverse: id => id === 'PlayersContainer' ? {
            GetChildCount: () => cards.length, GetChild: index => cards[index],
        } : null});
    }
    function entry(types, name, sideClass) {
        const actor = gamePanel('KillerContainer', [sideClass], {
            FindChildrenWithClassTraverse: key => key === 'killerInfo' ? [{text: name}] : [],
        });
        return gamePanel('feed-entry', types, {paneltype: 'CitadelHudInfoFeed',
            FindChildTraverse: key => key === 'KillerContainer' ? actor : null});
    }
    const amber = card('Amber player', 0, []);
    const sapphire = card('Sapphire player', 6, []);
    const bossLabel = {text: '6:00'};
    const bossTimer = gamePanel('RejuvenatorTimer', ['midboss_cooldown'], {
        FindChildTraverse: id => id === 'MidbossTimerLabel' ? bossLabel : null,
    });
    const minimapLabel = {text: ''};
    const minimapBoss = gamePanel('', ['map_button', 'mid_boss'], {
        FindChildrenWithClassTraverse: key => key === 'midboss_timer' ? [minimapLabel] : [],
    });
    const maps = {
        minimap_persp: gamePanel('minimap_persp', [], {
            BHasClass: name => observing && name === 'TeamSpectator', GetParent: () => null,
            FindChildrenWithClassTraverse: key => key === 'mid_boss' ? [minimapBoss] : [],
        }),
        TopBar: gamePanel('TopBar', [], {FindChildTraverse: id => ({
            TeamFriendly: team(amber), TeamEnemy: team(sapphire), GameTime: {text: gameClock},
            RejuvenatorTimer: bossTimer, MidbossTimerLabel: bossLabel,
        })[id]}),
        DataFeed: gamePanel('DataFeed', [], {
            FindChildrenWithClassTraverse: key => entries.filter(row => row.BHasClass(key)),
        }),
    };
    vm.runInNewContext(script, {Date: {now: () => now}, $: {
        GetContextPanel: () => gamePanel('WindowRoot', [], {FindChildTraverse: id => maps[id]}),
        Schedule: (_, callback) => { tick = callback; },
        Msg: line => {
            const full = '[DOA-TELEMETRY] ';
            const partial = '[DOA-TELEMETRY-PART] ';
            if (line.startsWith(full)) emitted.push(JSON.parse(line.slice(full.length)));
            if (line.startsWith(partial)) {
                const packet = JSON.parse(line.slice(partial.length));
                if (!fragments.has(packet.sequence)) fragments.set(packet.sequence, []);
                const chunks = fragments.get(packet.sequence);
                chunks[packet.index] = packet.part;
                if (chunks.filter(Boolean).length === packet.total) emitted.push(JSON.parse(chunks.join('')));
            }
        },
    }});
    const recent = kind => emitted.findLast(packet => packet.kind === kind);
    const advance = () => { now += 1000; tick(); };

    entries = [entry(['bossDied', 'midBoss'], 'Amber player', 'team_1')];
    tick();
    const old = recent('midboss')?.midBoss;
    assert.equal(old?.killedBy, 2);
    assert.equal(old.killedAt, null);

    entries = [entry(['bossDied'], 'Amber player', 'team_1')];
    advance();
    assert.equal(recent('midboss').midBoss.id, old.id);

    entries.push(entry(['bossDied', 'midBoss'], 'Amber player', 'team_1'));
    advance();
    const kill = recent('midboss').midBoss;
    assert.notEqual(kill.id, old.id);
    assert.equal(kill.killedBy, 2);
    assert.equal(kill.killedAt, now);

    entries.push(entry(['isRejuvenatorPickup'], 'Sapphire player', 'team_2'));
    sapphire.tags.add('HasRebirthAndRejuv');
    advance();
    const firstClaim = recent('midboss').midBoss;
    assert.match(firstClaim.claimId ?? '', /:claim:[0-9]+$/);
    assert.deepEqual(firstClaim, {...kill, claimedBy: 3, claimedAt: now, claimId: firstClaim.claimId});
    assert.equal(recent('roster').gameClock, '14:37');
    assert.equal(recent('roster').teams[1].players[0].rejuvenator, 'ready');
    assert.equal(recent('roster').midBossTimer, '6:00');

    bossTimer.tags.delete('midboss_cooldown');
    bossTimer.tags.add('has_rejuv');
    gameClock = '14:39';
    advance();
    assert.equal(recent('roster').midBossTimer, '5:58', 'the hidden native label keeps its old text');
    advance();
    assert.equal(recent('roster').midBossTimer, '5:58', 'pause keeps the match clock still');

    gameClock = '14:45';
    minimapBoss.tags.add('midboss_spawned');
    advance();
    assert.equal(recent('roster').midBossTimer, null, 'do not reuse a countdown after spawn');

    minimapBoss.tags.delete('midboss_spawned');
    minimapLabel.text = '<b>4:12</b>';
    gameClock = '14:46';
    advance();
    assert.equal(recent('roster').midBossTimer, null, 'a single minimap label can also be stale');
    minimapLabel.text = '<b>4:11</b>';
    gameClock = '14:47';
    advance();
    assert.equal(recent('roster').midBossTimer, '4:11');
    gameClock = '14:48';
    advance();
    assert.equal(recent('roster').midBossTimer, '4:10');

    sapphire.tags.delete('HasRebirthAndRejuv');
    entries.push(entry(['isRejuvenatorUsed'], 'Someone else', 'team_2'));
    advance();
    assert.equal(recent('roster').teams[1].players[0].rejuvenator, undefined);

    sapphire.tags.add('HasRejuvenator');
    entries.push(entry(['isRejuvenatorUsed'], 'Sapphire player', 'team_2'));
    advance();
    assert.equal(recent('roster').teams[1].players[0].rejuvenator, 'spent');
    assert.equal(recent('roster').teams[0].players[0].rejuvenator, undefined);

    entries = [entry(['isRejuvenatorPickup'], 'Amber player', 'team_1')];
    advance();
    const secondClaim = recent('midboss').midBoss;
    assert.notEqual(secondClaim.claimId, firstClaim.claimId);
    assert.deepEqual(secondClaim, {...kill, claimedBy: 2, claimedAt: now, claimId: secondClaim.claimId});
    assert.equal(recent('roster').teams[1].players[0].rejuvenator, 'spent');

    entries.push(entry(['isRejuvenatorUsed'], 'Amber player', 'team_1'));
    advance();
    assert.equal(recent('roster').teams[0].players[0].rejuvenator, 'spent');

    entries.push(entry(['isRejuvenatorPickup'], 'Sapphire player', 'team_2'));
    advance();
    const thirdClaim = recent('midboss').midBoss;
    assert.notEqual(thirdClaim.claimId, firstClaim.claimId);
    assert.notEqual(thirdClaim.claimId, secondClaim.claimId);
    assert.deepEqual(thirdClaim, {...kill, claimedBy: 3, claimedAt: now, claimId: thirdClaim.claimId});
    assert.equal(recent('roster').teams[0].players[0].rejuvenator, 'spent');
    assert.equal(recent('roster').teams[1].players[0].rejuvenator, 'ready');

    amber.tags.add('HasRejuvenator');
    for (let elapsed = 0; elapsed < 8; elapsed += 1) advance();
    assert.equal(recent('roster').teams[0].players[0].rejuvenator, undefined,
        'a consumed charge expires even if the native ready class is stale');
    assert.equal(recent('roster').teams[1].players[0].rejuvenator, 'ready');

    observing = false;
    advance();
    assert.equal(recent('midboss').midBoss, null);
});
