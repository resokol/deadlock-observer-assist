import assert from 'node:assert/strict';
import { test } from 'node:test';
import { MatchEvents } from '../observer_assist/source_tv/match_events.mjs';

function entity(index, handle, className, fields) {
    return { index, handle, class: { name: className }, getField: name => fields[name] };
}

const buyer = entity(6, 8472, 'CCitadelPlayerController', {
    m_iTeamNum: 2, m_iszPlayerName: 'Buyer', 'm_PlayerDataGlobal.m_nHeroID': 2, m_unLobbyPlayerSlot: 3,
});
const victim = entity(13, 1824, 'CCitadelPlayerController', {
    m_iTeamNum: 3, m_iszPlayerName: 'Victim', 'm_PlayerDataGlobal.m_nHeroID': 7, m_unLobbyPlayerSlot: 5,
});
const buyerPawn = entity(2167, 26, 'CCitadelPlayerPawn', { m_hController: 8472 });
const victimPawn = entity(2047, 27, 'CCitadelPlayerPawn', { m_hController: 1824 });
const entities = [buyer, victim, buyerPawn, victimPawn];
const demo = {
    getEntity: index => entities.find(entity => entity.index === index),
    getEntityByHandle: handle => entities.find(entity => entity.handle === handle),
};

test('records purchases in same-tick order against the network slot owner', () => {
    const events = new MatchEvents('33394286');
    events.record(demo, 15238, 202, 'purchase', { purchaserPlayerSlot: 5, abilityId: 1998374645, change: 0 });
    events.record(demo, 15238, 202, 'purchase', { purchaserPlayerSlot: 5, abilityId: 754480263, change: 0 });
    events.record(demo, 15239, 203, 'purchase', { purchaserPlayerSlot: 5, abilityId: 1998374645, change: 2 });
    events.record(demo, 15240, 204, 'purchase', { purchaserPlayerSlot: 5, abilityId: 1998374645, change: 4 });

    const purchases = events.purchasesFor(buyer);
    assert.deepEqual(purchases.map(({ itemId, gameSeconds }) => [itemId, gameSeconds]), [
        [1998374645, 202], [754480263, 202],
    ]);
    assert.notEqual(purchases[0].id, purchases[1].id);
    assert.deepEqual(events.purchasesFor(victim), []);
});

test('uses the credited scorer and does not invent an unavailable soul award', () => {
    const events = new MatchEvents('33394286');
    events.record(demo, 15409, 205, 'kill', {
        entindexVictim: 2047, entindexScorer: 2167, entindexAttacker: 111,
        entindexAssisters: [111], firstBlood: true,
    });

    assert.equal(events.kills.length, 1);
    assert.equal(events.kills[0].assistsComplete, false);
    const { kind, gameSeconds, killer, victim: killed, assists, firstBlood, souls } = events.kills[0];
    assert.deepEqual({ kind, gameSeconds, killer, killed, assists, firstBlood, souls }, {
        kind: 'kill', gameSeconds: 205, killer: { team: 2, name: 'Buyer', heroId: 2 },
        killed: { team: 3, name: 'Victim', heroId: 7 }, assists: [], firstBlood: true, souls: undefined,
    });
});

test('confirmed kill triggers a full snapshot at the next completed demo packet, not one second later', async () => {
    const { SnapshotGate } = await import('../observer_assist/source_tv/match_events.mjs');
    const gate = new SnapshotGate();
    assert.equal(gate.wants(100), true);
    gate.sent(100,64);
    assert.equal(gate.wants(103), false);
    const events = new MatchEvents('42');
    assert.equal(events.record(demo, 104, 2.2, 'kill', {entindexVictim:99999}), false);
    assert.equal(gate.wants(104), false);
    if (events.record(demo, 104, 2.2, 'kill', {entindexVictim:2047, entindexScorer:2167})) gate.urgent();
    assert.equal(gate.wants(104), true);
    gate.sent(104,64);
    assert.equal(gate.wants(105), false);
    assert.equal(gate.wants(168), true);
});

test('the trailing combat hit schedules a bounded snapshot instead of waiting a second', async () => {
    const { SnapshotGate } = await import('../observer_assist/source_tv/match_events.mjs');
    const gate = new SnapshotGate();
    gate.sent(100,64);
    gate.combat(101,64);
    assert.equal(gate.wants(115),false);
    assert.equal(gate.wants(116),true);
    gate.sent(116,64);
    gate.combat(141,64);
    assert.equal(gate.wants(141),true);
});

test('replicated match clock follows pauses, late join and older recordings', async () => {
    const { matchClockSeconds } = await import('../observer_assist/source_tv/match_events.mjs');
    const fields = {m_nMatchClockUpdateTick:6000, m_flMatchClockAtLastUpdate:560, m_flGameStartTime:2};
    const rules = {getField: key => fields[key.split('.').at(-1)]};
    assert.equal(matchClockSeconds(rules, 6120, 60), 562);
    fields.m_bServerPaused = true;
    assert.equal(matchClockSeconds(rules, 6120, 60), 560);
    fields.m_nMatchClockUpdateTick = undefined;
    fields.m_nPauseStartTick = 0;
    fields.m_nTotalPausedTicks = 60;
    assert.equal(matchClockSeconds(rules, 6120, 60), 99);
    assert.equal(matchClockSeconds(rules, 6120, 0), null);
});
