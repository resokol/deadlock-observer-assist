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
    const teammate = card('Sapphire teammate', 7, []);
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
            TeamFriendly: team(amber), TeamEnemy: team(sapphire, teammate), GameTime: {text: gameClock},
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
    assert.deepEqual(firstClaim, {...kill, claimedBy: 3, claimedAt: now, claimId: firstClaim.claimId,
        claims:[{id:firstClaim.claimId, side:3, player:'Sapphire player', at:now}]});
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
    assert.deepEqual(secondClaim, {...kill, claimedBy: 2, claimedAt: now, claimId: secondClaim.claimId,
        claims:[...firstClaim.claims, {id:secondClaim.claimId, side:2, player:'Amber player', at:now}]});
    assert.equal(recent('roster').teams[1].players[0].rejuvenator, 'spent');

    entries.push(entry(['isRejuvenatorUsed'], 'Amber player', 'team_1'));
    advance();
    assert.equal(recent('roster').teams[0].players[0].rejuvenator, 'spent');

    entries.push(entry(['isRejuvenatorPickup'], 'Sapphire teammate', 'team_2'));
    advance();
    const teammateClaim = recent('midboss').midBoss;
    assert.equal(recent('roster').teams[1].players[0].rejuvenator, 'spent',
        'a teammate pickup does not reset a consumed player badge');
    entries.push(entry(['isRejuvenatorPickup'], 'Sapphire player', 'team_2'),
        entry(['isRejuvenatorPickup'], 'Sapphire player', 'team_2'));
    advance();
    const thirdClaim = recent('midboss').midBoss;
    assert.notEqual(thirdClaim.claimId, firstClaim.claimId);
    assert.notEqual(thirdClaim.claimId, secondClaim.claimId);
    assert.deepEqual(thirdClaim.claims.slice(0, -2), teammateClaim.claims);
    assert.deepEqual(thirdClaim.claims.slice(-2).map(claim => [claim.side, claim.player]), [
        [3, 'Sapphire player'], [3, 'Sapphire player']]);
    assert.equal(new Set(thirdClaim.claims.map(claim => claim.id)).size, 5);
    assert.equal(thirdClaim.claims.at(-1).id, thirdClaim.claimId);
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

function countdownSampler() {
    const fragments = new Map();
    let now = 1000;
    let tick;
    const emitted = [];
    const panel = (classes = [], props = {}) => ({
        IsValid: () => true,
        BHasClass: name => classes.includes(name),
        FindChildTraverse: () => null,
        FindChildrenWithClassTraverse: () => [],
        GetParent: () => null,
        ...props,
    });
    const clock = {text: '10:00'};
    const label = {text: '6:00'};
    const mapLabel = {text: ''};
    const timerClasses = ['midboss_cooldown'];
    const markerClasses = ['map_button'];
    const timer = panel(timerClasses, {
        FindChildTraverse: id => id === 'MidbossTimerLabel' ? label : null,
    });
    const marker = panel(markerClasses, {
        FindChildrenWithClassTraverse: key => key === 'midboss_timer' ? [mapLabel] : [],
    });
    const top = panel([], {FindChildTraverse: id => ({GameTime: clock, RejuvenatorTimer: timer})[id]});
    const newMap = () => panel(['TeamSpectator'], {
        FindChildrenWithClassTraverse: key => key === 'mid_boss' ? [marker] : [],
    });
    let minimap = newMap();
    const endClasses = [];
    const matchEnd = panel(endClasses, {paneltype: 'CitadelHudMatchEnd'});
    let livePlayer='';
    const debug=panel([], {text:''});
    const target=panel([], {FindChildrenWithClassTraverse:key=>key==='playerName' && livePlayer ? [{text:livePlayer}] : []});
    const health=panel([], {FindChildrenWithClassTraverse:key=>key==='currentHealthLabel' ? [{text:'100'}] :
        key==='totalHealthLabel' ? [{text:'120'}] : []});
    const root = panel([], {FindChildTraverse: id => ({TopBar: top, minimap_persp: minimap, MatchEnd: matchEnd,
        ClientServerDebugStats:debug,spectate_target:target,health_and_abilities_container:health})[id]});
    vm.runInNewContext(script, {Date: {now: () => now}, $: {
        GetContextPanel: () => root,
        Schedule: (_, callback) => { tick = callback; },
        Msg: line => {
            const prefix = '[DOA-TELEMETRY] ';
            if (line.startsWith(prefix)) emitted.push(JSON.parse(line.slice(prefix.length)));
            const partial = '[DOA-TELEMETRY-PART] ';
            if (line.startsWith(partial)) {
                const packet = JSON.parse(line.slice(partial.length));
                if (!fragments.has(packet.sequence)) fragments.set(packet.sequence, []);
                const chunks = fragments.get(packet.sequence);
                chunks[packet.index] = packet.part;
                if (chunks.filter(Boolean).length === packet.total) emitted.push(JSON.parse(chunks.join('')));
            }
            assert.ok(!line.includes('sampler diagnostic:'), line);
        },
    }});
    return {
        timerClasses, markerClasses, endClasses,
        nextMatch() { minimap = newMap(); },
        set player(value) { livePlayer=value; },
        set matchId(value) { debug.text=value; },
        get endPackets() { return emitted.filter(packet=>packet.kind==='match-end'); },
        get roster() { return emitted.findLast(packet => packet.kind === 'roster'); },
        sample(gameClock, topText, mapText = '') {
            clock.text = gameClock;
            label.text = topText;
            mapLabel.text = mapText;
            now += 1000;
            tick();
            return emitted.findLast(packet => packet.kind === 'roster')?.midBossTimer;
        },
    };
}

test('keeps one match-clock deadline when native labels update out of phase', () => {
    const sampler = countdownSampler();
    assert.equal(sampler.sample('10:00', '6:00'), '6:00');
    assert.equal(sampler.sample('10:01', '6:00'), '5:59');
    assert.equal(sampler.sample('10:01', '5:58'), '5:59', 'a native label may update before the match clock');
    assert.equal(sampler.sample('10:02', '5:58'), '5:58');
    assert.equal(sampler.sample('10:03', '5:59'), '5:57', 'a stale top label must not increase the countdown');
    assert.equal(sampler.sample('10:03', '5:56'), '5:57', 'wall time and label changes do not advance a paused match');
    assert.equal(sampler.sample('10:04', '5:56'), '5:56');
});

test('does not reanchor a verified minimap countdown on coarse label updates', () => {
    const sampler = countdownSampler();
    sampler.timerClasses.length = 0;
    assert.equal(sampler.sample('10:00', '', '6:00'), null);
    assert.equal(sampler.sample('10:01', '', '5:59'), '5:59');
    assert.equal(sampler.sample('10:02', '', '5:59'), '5:58');
    assert.equal(sampler.sample('10:03', '', '5:58'), '5:57', 'late native updates must not hold a second twice');
    assert.equal(sampler.sample('10:04', '', '5:56'), '5:56');
});

test('reacquires the native countdown after replay seeks and a new spawn cycle', () => {
    const sampler = countdownSampler();
    assert.equal(sampler.sample('10:00', '6:00'), '6:00');
    assert.equal(sampler.sample('09:00', '7:00'), '7:00', 'a backwards replay seek resets the deadline');
    assert.equal(sampler.sample('12:00', '4:00'), '4:00', 'a forward replay seek resets the deadline');
    sampler.markerClasses.push('midboss_spawned');
    assert.equal(sampler.sample('12:01', '4:00'), null);
    sampler.markerClasses.pop();
    assert.equal(sampler.sample('12:02', '6:00'), '6:00', 'a new boss cooldown has its own deadline');
});


test('publishes a stable match-clock respawn deadline and clears it on spawn', () => {
    const sampler = countdownSampler();
    sampler.sample('10:00', '6:00');
    assert.equal(sampler.roster.midBossRespawnAt, 960);
    sampler.sample('10:01', '5:58');
    assert.equal(sampler.roster.midBossRespawnAt, 960);
    sampler.sample('08:00', '1:00');
    assert.equal(sampler.roster.midBossRespawnAt, 540, 'replay seeks acquire a new match-clock deadline');
    sampler.markerClasses.push('midboss_spawned');
    sampler.sample('08:01', '1:00');
    assert.equal(sampler.roster.midBossRespawnAt, null);
});

test('never recreates the boss countdown from reset game labels on the result screen', () => {
    const sampler = countdownSampler();
    assert.equal(sampler.sample('26:00', '2:00'), '2:00');
    sampler.endClasses.push('ShowMatchEnd', 'MatchFinished');
    assert.equal(sampler.sample('26:01', '1:59'), null);
    assert.equal(sampler.roster.matchEnded, true);
    // End-screen transitions can remove the class and leave stale/reset labels.
    sampler.endClasses.length = 0;
    assert.equal(sampler.sample('5:10', '3:50'), null);
    assert.equal(sampler.sample('5:11', '3:49'), null);
    assert.equal(sampler.roster.matchEnded, true);
    sampler.nextMatch();
    assert.equal(sampler.sample('1:00', '8:00'), '8:00');
    assert.equal(sampler.roster.matchEnded, false);
});

test('announces only witnessed availability after a live countdown, never initial or retained availability', () => {
    const s = countdownSampler();
    s.timerClasses.splice(0,1,'midboss_available');
    s.sample('12:00','');
    assert.equal(s.roster.midBossAvailable,true);
    assert.equal(s.roster.midBossSpawnedAt,undefined);
    s.timerClasses.splice(0,1,'midboss_cooldown');
    s.sample('13:00','0:02');
    s.sample('13:01','0:01');
    s.timerClasses.splice(0,1,'midboss_available');
    s.sample('13:02','');
    const stamp = s.roster.midBossSpawnedAt;
    assert.ok(stamp>0);
    s.sample('13:03','');
    assert.equal(s.roster.midBossSpawnedAt,stamp);
    s.nextMatch();
    s.sample('12:00','');
    assert.equal(s.roster.midBossSpawnedAt,undefined);
});

test('ignores hidden stale MatchFinished and exports only actual victory team classes', () => {
    const s = countdownSampler();
    s.endClasses.push('MatchFinished','Team1Victory');
    assert.equal(s.sample('15:00','2:00'),'2:00');
    assert.equal(s.roster.matchEnded,false);
    s.endClasses.push('ShowMatchEnd');
    s.sample('15:01','1:59');
    assert.equal(s.roster.matchEnded,true);
    assert.equal(s.roster.finalEvidence,'native-visible-match-end');
    assert.equal(s.roster.winningSide,2);
    s.nextMatch();
    s.endClasses.length=0;
    s.sample('00:30','8:30');
    s.endClasses.push('MatchFinished','ShowMatchEnd','Team2Victory');
    s.sample('20:00','');
    assert.equal(s.roster.winningSide,3);
});


test('reused same HUD and map clear old terminal on verified live restart without new debug ID', () => {
    const s=countdownSampler();
    s.player='A';
    s.matchId='148448525';
    s.sample('28:39','');
    s.endClasses.push('ShowMatchEnd','MatchFinished','Team1Victory');
    s.sample('28:40','');
    const prior=s.endPackets.at(-1);
    assert.equal(prior.matchId,'148448525');
    assert.equal(prior.gameClock,'28:40');
    assert.equal(prior.winningSide,2);
    // Native debug label is delayed until far into the next game; the same
    // panel and stream remain alive, as in the live tournament console log.
    s.endClasses.length=0;
    s.player='B';
    s.sample('01:42','');
    s.sample('01:43','');
    s.sample('01:44','');
    const live=s.roster;
    assert.equal(live.matchEnded,false);
    assert.equal(live.matchLifecycle,prior.matchLifecycle+1);
    assert.equal(live.identityPending,true);
    assert.equal(live.matchId,undefined);
    s.matchId='148452737';
    s.sample('10:47','');
    assert.equal(s.roster.matchId,'148452737');
    assert.equal(s.roster.matchEnded,false);
    s.endClasses.push('ShowMatchEnd','MatchFinished','Team2Victory');
    s.sample('30:12','');
    assert.equal(s.endPackets.at(-1).matchId,'148452737');
    assert.equal(s.endPackets.at(-1).winningSide,3);
});
