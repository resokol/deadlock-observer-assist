const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');

const script = fs.readFileSync(path.join(__dirname, '../observer_assist/hud_web/client.js'), 'utf8');
const state = value => ({preview: false, telemetry: {players: value}, settings: {leftColor: '#f00'}, opacity: 85});

function client(search = '') {
    let now = 100, serial = 0, response = null;
    const timers = new Map(), delivered = [], streams = [];
    const window = {};
    window.top = window;
    class EventSource {
        constructor(url) { this.url = url; streams.push(this); }
        close() { this.closed = true; }
        send(value) { this.onmessage({data: JSON.stringify(value)}); }
        error() { this.onerror(); }
    }
    const document = {
        getElementById: () => null,
        documentElement: {style: {}, dataset: {}, toggleAttribute() {}},
    };
    vm.runInNewContext(script, {
        window, document, EventSource, URLSearchParams, AbortSignal,
        location: new URL('http://localhost:53557/hud/packages/battle-report/' + search),
        MutationObserver: class {observe() {} disconnect() {}},
        Date: {now: () => now},
        setTimeout: (fn, delay) => { timers.set(++serial, {fn, at: now + delay}); return serial; },
        clearTimeout: id => timers.delete(id),
        fetch: async () => {
            const value = await response;
            if (value instanceof Error) throw value;
            return {ok: Boolean(value), json: async () => value};
        },
    });
    const stop = window.DeadlockHUD.subscribe(s => delivered.push(s));
    return {
        streams, delivered, timers, stop, set response(v) { response = v; },
        async tick(ms) {
            const target = now + ms;
            while (true) {
                const due = [...timers.entries()].sort((a,b)=>a[1].at-b[1].at)[0];
                if (!due || due[1].at > target) break;
                const [id, item] = due;
                timers.delete(id); now = item.at;
                await item.fn();
                await Promise.resolve();
                await Promise.resolve();
            }
            now = target;
        },
        async flush() { await Promise.resolve(); await Promise.resolve(); await Promise.resolve(); },
    };
}

test('retains last valid telemetry on isolated SSE and fallback failures, reconnects', async () => {
    const hud = client();
    const original = state(1);
    hud.streams[0].send(original);
    hud.response = new Error('briefly offline');
    hud.streams[0].error();
    await hud.flush();
    await hud.tick(1250);
    assert.equal(hud.delivered.length, 1);
    assert.equal(JSON.stringify(hud.delivered[0]), JSON.stringify(original));
    hud.response = state(2);
    await hud.tick(700);
    assert.equal(hud.delivered.at(-1).telemetry.players, 2);
    await hud.tick(4000);
    assert.ok(hud.streams.length > 1);
    hud.streams.at(-1).send(state(3));
    hud.response = state(99);
    await hud.tick(1000);
    assert.equal(hud.delivered.at(-1).telemetry.players, 3);
    hud.stop();
    assert.equal(hud.timers.size, 0);
});

test('editor and monitor poll without taking a long-lived broadcast connection', async () => {
    for (const search of ['?preview=1', '?poll=1']) {
        const hud = client(search);
        hud.response = state(1);
        await hud.flush();
        await hud.tick(500);
        assert.equal(hud.streams.length, 0);
        assert.equal(hud.delivered.at(-1).telemetry.players, 1);
        hud.response = state(2);
        await hud.tick(750);
        assert.equal(hud.delivered.at(-1).telemetry.players, 2);
        hud.stop();
    }
});

test('sustained disconnect clears unavailable telemetry once but retains settings, then restores', async () => {
    const hud = client();
    hud.streams[0].send(state(1));
    hud.response = null;
    hud.streams[0].error();
    await hud.flush();
    await hud.tick(5000);
    assert.equal(hud.delivered.length, 2);
    assert.equal(hud.delivered[1].telemetry, null);
    assert.equal(hud.delivered[1].settings.leftColor, '#f00');
    await hud.tick(1000);
    assert.equal(hud.delivered.length, 2);
    hud.response = state(4);
    await hud.tick(1000);
    assert.equal(hud.delivered.at(-1).telemetry.players, 4);
    hud.stop();
});

test('a successful explicit no-match state clears immediately', () => {
    const hud = client();
    hud.streams[0].send(state(1));
    hud.streams[0].send({preview:false, telemetry:null, settings:{}});
    assert.equal(hud.delivered.at(-1).telemetry, null);
    hud.stop();
});


test('late fallback HTTP reply cannot overwrite newer SSE state', async () => {
    const hud = client();
    hud.streams[0].send(state(1));
    let resolve;
    hud.response = new Promise(done => { resolve = done; });
    hud.streams[0].error();
    await hud.tick(5000);
    hud.streams.at(-1).send(state(3));
    resolve(state(2));
    await hud.flush();
    await hud.flush();
    assert.equal(hud.delivered.at(-1).telemetry.players, 3);
    hud.stop();
});

test('malformed SSE payload does not clear the last valid state', async () => {
    const hud = client();
    hud.streams[0].send(state(1));
    hud.streams[0].onmessage({data: '{"bad":true}'});
    await hud.flush();
    assert.equal(hud.delivered.length, 1);
    hud.stop();
});
