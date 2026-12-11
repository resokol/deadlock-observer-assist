const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');

const script = fs.readFileSync(path.join(__dirname, '../observer_assist/hud_web/active.js'), 'utf8');

async function viewer(search, initial) {
    const requests = [];
    const location = new URL('http://localhost:53557/hud/' + search);
    let active = initial;
    let now = 100;
    let nextPoll;
    let current = createFrame();
    const observer = {id: 'observer-layer', hidden: true};
    const editorMap = {id:'editor-minimap',hidden:true,style:{},getAttribute(name){return this[name];}};
    const win={addEventListener(){}};

    function createFrame() {
        return {
            id: 'overlay', title: 'Deadlock HUD', hidden: true, style: {},
            addEventListener(event, handler) { this[event] = handler; },
            replaceWith(frame) { current = frame; },
            removeAttribute(name) { delete this[name]; },
            finishLoad(scheme, url = this.src) {
                this.contentDocument = {
                    URL: new URL(url, location).href,
                    documentElement: {}, readyState: 'complete',
                    defaultView: {getComputedStyle: () => ({colorScheme: scheme})},
                };
                this.load();
            },
        };
    }

    await vm.runInNewContext(script, {
        AbortSignal, URL, URLSearchParams, location, innerWidth: 640, innerHeight: 360, window:win, Date: {now: () => now},
        document: {getElementById: id => id === 'observer-layer' ? observer : id === 'editor-minimap' ? editorMap : current, createElement: createFrame},
        fetch: async url => {
            requests.push(url);
            if (active instanceof Error) throw active;
            return {ok: Boolean(active), json: async () => active};
        },
        setTimeout: callback => { nextPoll = callback; },
    });
    return {requests, observer, editorMap, win, get frame() { return current; },
        get now() { return now; },
        async poll(value, elapsed = 200) { now += elapsed; active = value; await nextPoll(); }};
}

test('capture prepares graphics only after the essential HUD document loads', async () => {
    const active = {id: 'battle-report', revision: 'one', opacity: 100};
    const capture = await viewer('', active);
    assert.equal(capture.observer.src, undefined);
    capture.frame.finishLoad('dark');
    assert.equal(capture.observer.src, '/hud/graphics/');
    assert.equal(capture.observer.hidden, false);
    const desktop = await viewer('?desktop=1', active);
    desktop.frame.finishLoad('dark');
    assert.equal(desktop.observer.src, undefined);
});

test('replaces a package frame and synchronizes the current scheme and opacity', async () => {
    const hud = await viewer('?preview=1&variant=player', {id: 'first', revision: 'one', opacity: 80});
    const first = hud.frame;
    assert.equal(first.src, '/hud/packages/first/?v=one&preview=1&variant=player');
    first.finishLoad('dark');
    assert.equal(first.hidden, false);
    assert.equal(first.style.colorScheme, 'dark');

    await hud.poll({id: 'second', revision: 'two', opacity: 45});
    const second = hud.frame;
    assert.notEqual(first, second);
    assert.equal(second.hidden, true);
    assert.equal(second.style.opacity, 0.45);
    first.finishLoad('dark');
    assert.equal(second.hidden, true);
    second.finishLoad('light', 'about:blank');
    assert.equal(second.hidden, true);
    second.finishLoad('normal');
    assert.equal(second.style.colorScheme, 'normal');
    assert.equal(second.hidden, false);
});

test('keeps a named studio frame alive through layout and opacity changes', async () => {
    const hud = await viewer('?package=studio&variant=scoreboard',
        {id: 'studio', revision: 'one', studio: true, opacity: 100});
    const frame = hud.frame;
    assert.equal(frame.src, '/hud-editor/overlay.html?package=studio&variant=scoreboard');
    frame.finishLoad('dark');
    await hud.poll({id: 'studio', revision: 'two', studio: true, opacity: 50});
    assert.equal(hud.frame, frame);
    assert.equal(frame.style.opacity, 0.5);
    assert.deepEqual(hud.requests, Array(2).fill('/api/v1/huds/active?package=studio'));
});

test('desktop and OBS follow the saved variant while pinned links retain their requested layout', async () => {
    const original = {id: 'battle-report', revision: 'one', opacity: 100};
    const centered = {...original, variant: 'center-vitals'};
    const active = await viewer('', original);
    const frame = active.frame;
    await active.poll(centered);
    assert.notEqual(active.frame, frame);
    assert.equal(active.frame.src, '/hud/packages/battle-report/?v=one&variant=center-vitals');
    await active.poll(original);
    assert.equal(active.frame.src, '/hud/packages/battle-report/?v=one');

    for (const [search, expected] of [['?variant=', ''], ['?variant=player', '&variant=player']]) {
        const pinned = await viewer(search, centered);
        assert.equal(pinned.frame.src, '/hud/packages/battle-report/?v=one' + expected);
    }
});

test('telemetry opens independently and never replaces the click-through game HUD', async () => {
    const active = {id: 'battle-report', revision: 'one', opacity: 100, variant: 'telemetry'};
    const desktop = await viewer('?desktop=1', active);
    assert.equal(desktop.frame.src, '/hud/packages/battle-report/?v=one');
    const inspector = await viewer('?package=battle-report&variant=telemetry', active);
    assert.equal(inspector.frame.src, '/hud/packages/battle-report/?v=one&variant=telemetry');
    const clone = await viewer('?desktop=1', {...active, id: 'battle-report-stock-2'});
    assert.equal(clone.frame.src, '/hud/packages/battle-report-stock-2/?v=one');
});


test('transient metadata failures never unload or hide a working HUD', async () => {
    const active = {id: 'battle-report', revision: 'one', opacity: 100};
    const hud = await viewer('', active);
    const frame = hud.frame;
    frame.finishLoad('dark');
    const src = frame.src;
    await hud.poll(new Error('temporary disconnect'));
    assert.equal(hud.frame, frame);
    assert.equal(frame.hidden, false);
    assert.equal(frame.src, src);
    await hud.poll(null, 500);
    assert.equal(frame.hidden, false);
    await hud.poll(active);
    assert.equal(hud.frame, frame);
    assert.equal(frame.hidden, false);
    assert.equal(frame.src, src);
});

test('metadata failures leave a frame with recent match data visible', async () => {
    const hud = await viewer('', {id: 'battle-report', revision: 'one', opacity: 100});
    const frame = hud.frame;
    frame.finishLoad('dark');
    frame.contentDocument.documentElement.dataset = {hudFrameAt: String(hud.now)};
    await hud.poll(null);
    await hud.poll(null, 4500);
    assert.equal(frame.hidden, false);
    frame.contentDocument.documentElement.dataset.hudFrameAt = String(hud.now);
    await hud.poll(null, 7500);
    assert.equal(frame.hidden, false);
    await hud.poll(null, 600);
    assert.equal(frame.hidden, true);
});

test('sustained outage hides once and recovery reuses the same frame without reload', async () => {
    const active = {id: 'battle-report', revision: 'one', opacity: 100};
    const hud = await viewer('', active);
    const frame = hud.frame;
    frame.finishLoad('dark');
    await hud.poll(null);
    await hud.poll(null, 4500);
    assert.equal(frame.hidden, true);
    assert.ok(frame.src);
    await hud.poll(active);
    assert.equal(hud.frame, frame);
    assert.equal(frame.hidden, false);
});

test('malformed metadata never switches to a placeholder package revision', async () => {
    const active = {id: 'battle-report', revision: 'one', opacity: 100};
    const hud = await viewer('', active);
    const frame = hud.frame;
    frame.finishLoad('dark');
    await hud.poll({id: 'battle-report'});
    assert.equal(hud.frame, frame);
    assert.equal(frame.hidden, false);
    await hud.poll(active);
    assert.equal(hud.frame, frame);
});

test('observer renderer revision reloads only the graphic compositor, never on ordinary reconnect', async () => {
    const active = {id: 'battle-report', revision: 'one', observerRevision: 'renderer-a', opacity: 100};
    const hud = await viewer('', active);
    const base = hud.frame;
    base.finishLoad('dark');
    assert.equal(hud.observer.src, '/hud/graphics/?v=renderer-a');
    await hud.poll({...active, opacity: 75});
    assert.equal(hud.observer.src, '/hud/graphics/?v=renderer-a');
    await hud.poll(new Error('server restarting'), 4500);
    await hud.poll(active);
    assert.equal(hud.frame, base);
    assert.equal(hud.observer.src, '/hud/graphics/?v=renderer-a');
    await hud.poll({...active, observerRevision: 'renderer-b'});
    assert.equal(hud.frame, base);
    assert.equal(hud.observer.src, '/hud/graphics/?v=renderer-b');
    assert.equal(hud.observer.hidden, false);
});


test('operator preview fits the whole fixed 1920 by 1080 canvas', async () => {
    const hud=await viewer('?preview=1&fit=1&variant=',{id:'battle-report',revision:'one',opacity:100,variant:'scoreboard'});
    assert.equal(hud.frame.src,'/hud/packages/battle-report/?v=one&preview=1');
    assert.equal(hud.frame.style.width,'1920px');
    assert.equal(hud.frame.style.height,'1080px');
    assert.equal(hud.frame.style.transform,'scale(0.3333333333333333)');
});

test('editor minimap is isolated to the fitted test preview and responds to draft values', async () => {
    const data={id:'battle-report',revision:'one',opacity:100};
    for (const search of ['', '?editorMinimap=1', '?preview=1&fit=1']) {
        const surface=await viewer(search,data);
        assert.equal(surface.editorMap.hidden,true);
        assert.equal(surface.win.dhmSetEditorMinimap,undefined);
    }
    const edit=await viewer('?preview=1&fit=1&editorMinimap=1',data);
    const draft={nativeBackground:true,nativeBackdrop:true,nativeNumbers:'replace',
        nativeNumbersBroadcast:true,nativeNumbersObserver:false,nativeMinimapColors:'native'};
    edit.win.dhmSetEditorMinimap(draft);
    assert.equal(edit.editorMap.hidden,false);
    assert.equal(edit.editorMap.style.width,'112px');
    assert.match(edit.editorMap.src,/background=1&contour=1&numbers=replace/);
    edit.win.dhmSetEditorMinimap({...draft,nativeBackground:false,nativeNumbersBroadcast:false});
    assert.match(edit.editorMap.src,/background=0&contour=1&numbers=off/);
});
