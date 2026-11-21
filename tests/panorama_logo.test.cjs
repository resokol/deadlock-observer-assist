const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');

const script = fs.readFileSync(path.join(__dirname, '../observer_assist/panorama/match_id.js'), 'utf8');

function overlay(minimapOnly) {
    const classes = new Set();
    const messages = [];
    const icon = {style: {opacity: ''}, IsValid: () => true};
    const extraIcon = {style: {opacity: ''}, IsValid: () => true};
    const logoDetails = {style: {opacity: '0.3'}};
    let icons = [icon];
    let sample;
    const defaultStatus = {
        GetParent: () => clientStatus,
        BHasClass: () => false,
        FindChildrenWithClassTraverse: name => name === 'GameLogoIcon' ? icons : [logoDetails],
    };
    const clientStatus = {
        GetParent: () => root,
        BHasClass: () => false,
        FindChildTraverse: id => id === 'DefaultStatus' ? defaultStatus : null,
    };
    const root = {
        IsValid: () => true,
        BHasClass: name => classes.has(name),
        GetParent: () => null,
        FindChildTraverse: id => ({ClientStatus: clientStatus,
                                   ClientServerDebugStats: {text: '141283358'}})[id],
    };
    const compiled = minimapOnly ? script.replace('const hideDefaultLogo = false;', 'const hideDefaultLogo = true;') : script;
    vm.runInNewContext(compiled, {$: {
        GetContextPanel: () => root,
        Schedule: (_, next) => { sample = next; },
        Msg: message => messages.push(message),
    }});
    return {classes, messages, icon, logoDetails, tick: () => sample(), duplicate: () => { icons = [icon, extraIcon]; }};
}

test('only minimap packs hide the default in-game logo', () => {
    const normal = overlay(false);
    normal.tick();
    assert.equal(normal.icon.style.opacity, '');

    const minimap = overlay(true);
    minimap.tick();
    assert.equal(minimap.icon.style.opacity, '0.0');
    assert.equal(minimap.logoDetails.style.opacity, '0.3');
    assert.equal(minimap.messages[0], '[DOA-MATCH-ID] 141283358');
});

test('restores the original icon on menus or an ambiguous panel lookup', () => {
    const minimap = overlay(true);
    for (const name of ['InEscapeMenu', 'SettingsVisible', 'InHideout']) {
        minimap.tick();
        assert.equal(minimap.icon.style.opacity, '0.0');
        minimap.classes.add(name);
        minimap.tick();
        assert.equal(minimap.icon.style.opacity, '');
        minimap.classes.delete(name);
    }
    minimap.tick();
    minimap.duplicate();
    minimap.tick();
    assert.equal(minimap.icon.style.opacity, '');
});
