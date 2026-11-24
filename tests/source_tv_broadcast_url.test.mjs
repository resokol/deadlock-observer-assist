import assert from 'node:assert/strict';
import test from 'node:test';
import { resolveBroadcast } from '../observer_assist/source_tv/broadcast_url.mjs';

const match = '141939143';
const api = 'https://api.deadlock-api.com/v1/matches';
const relay = 'https://relay.example/141939143_1';

test('looks up the requested match in the live URL list', async () => {
    const result = await resolveBroadcast(match, async url => {
        assert.equal(url, `${api}/live/urls`);
        return Response.json([{ match_id: 10, broadcast_url: 'https://relay.example/10_1' },
            { match_id: Number(match), broadcast_url: relay }]);
    });
    assert.equal(result.href, relay);
});

test('reports the server reason when a match lookup returns HTTP 400', async () => {
    const calls = [];
    await assert.rejects(resolveBroadcast(match, async url => {
        calls.push(url);
        return calls.length === 1 ? Response.json([]) : Response.json({error: 'test reason'}, {status: 400});
    }), /141939143.*HTTP 400.*test reason.*SourceTV/);
    assert.deepEqual(calls, [`${api}/live/urls`, `${api}/${match}/live/url`]);
});

test('a direct SourceTV URL bypasses Deadlock API', async () => {
    assert.equal((await resolveBroadcast(`${relay}/sync`, assert.fail)).href, relay);
});
