const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');

const script = ['spectator_slots.js', 'native_hud_elements.js', 'native_objectives.js', 'health_sampler.js']
    .map(file => fs.readFileSync(path.join(__dirname, '../observer_assist/panorama', file), 'utf8')).join('\n');

class Panel {
    constructor(id, classes = [], children = [], properties = {}) {
        Object.assign(this, {id, classes: new Set(classes), children, paneltype: 'Panel', style: {}}, properties);
        for (const child of children) child.parent = this;
    }

    IsValid() { return true; }
    BHasClass(name) { return this.classes.has(name); }
    AddClass(name) { this.classes.add(name); }
    GetParent() { return this.parent; }
    GetChildCount() { return this.children.length; }
    GetChild(index) { return this.children[index]; }
    SetImage(image) {
        this.imageLoads = (this.imageLoads ?? 0) + 1;
        this.image = image;
    }
    DeleteAsync() { this.parent.children = this.parent.children.filter(child => child !== this); }
    descendants() { return this.children.flatMap(child => [child, ...child.descendants()]); }
    FindChildTraverse(id) { return this.descendants().find(panel => panel.id === id); }
    FindChildrenWithClassTraverse(name) { return this.descendants().filter(panel => panel.BHasClass(name)); }
}

const label = (id, name, text) => new Panel(id, name ? [name] : [], [], {paneltype: 'Label', text});
const panel = (id, classes, children) => new Panel(id, classes, children);
const charge = (start, degrees, classes = []) => panel('', ['charge', 'has_charge', ...classes], [
    new Panel('progress', ['charge_fg'], [], {style: {clip: `radial( 50.0% 50.0%, ${start}deg, ${degrees}deg )`}}),
]);

for (const mode of ['contour', 'transparent', 'stock']) test('preserves both floor layers with minimap mode ' + mode, () => {
    const transparent = mode === 'transparent';
    const frame = new Panel('minimap_frame', [], [], {style: {opacity: '0.85',
        backgroundImage: 'stock-image', backgroundColor: 'transparent', opacityMask: 'stock-mask'}});
    const street = new Panel('minimap_location', [], [], {style: {opacity: '0.8'}});
    const blur = new Panel('minimap_blur', [], [], {style: {opacity: '0.60'}});
    const canvas = new Panel('canvas', [], [], {style: {opacity: '1.0'}});
    const floors = [1,2,3].map(i => new Panel('', ['backgroundImage' + i], [], {paneltype: 'Image'}));
    const terrain = panel('MinimapBackgroundTest', [], [...floors,canvas]);
    const nativeMap = panel('hud_minimap', [], [terrain]);
    const root = panel('Hud', ['TeamSpectator'], [
        panel('minimap_persp', [], [panel('minimap_container', [], [blur, frame, nativeMap]), street]),
    ]);
    let now = 1000;
    let sample;
    const configured = script.replace('const nativeHudOptions = null;',
        'const nativeHudOptions = ' + JSON.stringify({minimapBackground: !transparent, customMinimapBackdrop: mode !== 'stock'}) + ';');
    vm.runInNewContext(configured, {Date: {now: () => now}, $: {
        CreatePanel(type,parent,id) {
            const image = new Panel(id, [], [], {paneltype:type});
            image.parent = parent;
            parent.children.push(image);
            return image;
        },
        GetContextPanel: () => root, Schedule: (_, callback) => { sample = callback; }, Msg: () => {},
    }});
    sample();
    // The full transparent HUD pass can also hide the stock frame. It never mounts a backdrop.
    assert.equal(frame.style.opacity, mode === 'stock' ? '0.85' : '0.0');
    assert.equal(frame.style.backgroundImage, 'stock-image');
    assert.equal(frame.style.opacityMask, 'stock-mask');
    const backdrop = terrain.FindChildTraverse('DhmMinimapBackdrop');
    if (mode !== 'contour') assert.equal(backdrop, undefined);
    else {
        assert.equal(backdrop.image, 's2r://panorama/images/doa/minimap_surface.vsvg');
        assert.equal(backdrop.style.zIndex, '-4');
        assert.equal(backdrop.style.opacity, '0.86');
        assert.equal(backdrop.hittest, false);
        floors[0].visible = false;
        floors[1].visible = true;
        now += 250;
        sample();
        assert.equal(terrain.FindChildTraverse('DhmMinimapBackdrop'), backdrop);
        assert.equal(backdrop.imageLoads, 1);
        assert.deepEqual(floors.map(floor => floor.style), [{},{},{}]);
        const newTerrain = panel('MinimapBackgroundTest', [], []);
        newTerrain.parent = nativeMap;
        nativeMap.children = [newTerrain];
        now += 250;
        sample();
        assert.equal(terrain.FindChildTraverse('DhmMinimapBackdrop'), undefined);
        assert.equal(newTerrain.FindChildTraverse('DhmMinimapBackdrop').image, backdrop.image);
    }
    assert.equal(blur.style.opacity, transparent ? '0.0' : '0.60');
    assert.equal(canvas.style.opacity, '1.0');
    assert.equal(street.style.opacity, '0.0');
    root.classes.clear();
    now += 250;
    sample();
    assert.equal(street.style.opacity, '0.8');
    assert.equal(terrain.FindChildTraverse('DhmMinimapBackdrop'), undefined);
    assert.equal(frame.style.opacity, '0.85');
});

test('colors spectator minimap hero backgrounds for both teams and restores the original styles', () => {
    const left = new Panel('BackgroundImage', [], [], {style: {backgroundColor: '#112233'}});
    const right = new Panel('BackgroundImage');
    const neutral = new Panel('BackgroundImage');
    const minimap = panel('minimap_persp', [], [
        panel('', ['map_button', 'player', 'team1'], [left]),
        panel('', ['map_button', 'player', 'team2'], [right]),
        panel('', ['map_button', 'boss', 'team1'], [neutral]),
    ]);
    const root = panel('Hud', ['TeamSpectator'], [minimap]);
    let now = 1000;
    let sample;
    const colors = {left: '#abcdef', right: '#fedcba'};
    const configured = script.replace('const nativeHudOptions = null;', 'const nativeHudOptions = ' +
        JSON.stringify({minimapTeamColors: colors}) + ';');
    vm.runInNewContext(configured, {Date: {now: () => now}, $: {
        GetContextPanel: () => root, Schedule: (_, callback) => { sample = callback; }, Msg: () => {},
    }});

    sample();
    assert.equal(left.style.backgroundColor, colors.left);
    assert.equal(right.style.backgroundColor, colors.right);
    assert.equal(neutral.style.backgroundColor, undefined);
    root.classes.clear();
    now += 250;
    sample();
    assert.equal(left.style.backgroundColor, '#112233');
    assert.equal(right.style.backgroundColor, '');
});

for (const oldState of ['hidden', 'zero area']) test('reapplies spectator colors after style reset and a ' + oldState + ' map replacement', () => {
    const oldImage = new Panel('BackgroundImage', [], [], {style: {backgroundColor: '#112233'}});
    let painted = '#112233', cached = painted;
    Object.defineProperty(oldImage.style, 'backgroundColor', {
        get: () => cached, set: value => { cached = value; painted = value; },
    });
    const oldMap = panel('minimap_persp', [], [
        panel('', ['map_button', 'player', 'team1'], [oldImage]),
    ]);
    const root = panel('Hud', ['TeamSpectator', 'localPlayerTeam1'], [oldMap]);
    let now = 1000, sample;
    const colors = {left: '#abcdef', right: '#fedcba'};
    const configured = script.replace('const nativeHudOptions = null;', 'const nativeHudOptions = ' +
        JSON.stringify({minimapTeamColors: colors}) + ';');
    vm.runInNewContext(configured, {Date: {now: () => now}, $: {
        GetContextPanel: () => root, Schedule: (_, callback) => { sample = callback; }, Msg: () => {},
    }});
    function tick() { now += 250; sample(); }
    tick();
    assert.equal(painted, colors.left);
    painted = '#112233'; // Rendered native color reset without invalidating inline JS style cache.
    tick();
    assert.equal(painted, colors.left, 'same panel gets recolored after native reset');

    const friendly = new Panel('BackgroundImage', [], [], {style: {backgroundColor: '#ffffff'}});
    const enemy = new Panel('BackgroundImage', [], [], {style: {backgroundColor: '#ff0000'}});
    const newMap = panel('minimap_persp', [], [
        panel('', ['map_button', 'player', 'friend'], [friendly]),
        panel('', ['map_button', 'player', 'enemy'], [enemy]),
    ]);
    // During layout replacement a previous panel can still be marked visible
    // while no pixels of its map are rendered.
    if (oldState === 'hidden') oldMap.visible = false;
    else {
        oldMap.actuallayoutwidth = 0;
        oldMap.actuallayoutheight = 0;
    }
    root.children.push(newMap);
    newMap.parent = root;
    tick();
    assert.equal(painted, '#112233', 'hidden previous match restores original color');
    assert.equal(friendly.style.backgroundColor, colors.left);
    assert.equal(enemy.style.backgroundColor, colors.right);

    root.classes.delete('localPlayerTeam1');
    root.classes.add('localPlayerTeam2');
    tick();
    assert.equal(friendly.style.backgroundColor, colors.right);
    assert.equal(enemy.style.backgroundColor, colors.left);

    root.classes.add('localPlayerTeam1');
    tick();
    assert.equal(friendly.style.backgroundColor, '#ffffff', 'ambiguous POV is not guessed');
    assert.equal(enemy.style.backgroundColor, '#ff0000');
    root.classes.delete('localPlayerTeam1');
    tick();
    assert.equal(friendly.style.backgroundColor, colors.right);
    root.classes.delete('TeamSpectator');
    tick();
    assert.equal(friendly.style.backgroundColor, '#ffffff');
    assert.equal(enemy.style.backgroundColor, '#ff0000');

    // Re-enter with the previous map retained as an invalid reference.
    oldMap.IsValid = () => false;
    oldMap.FindChildTraverse = () => { throw Error('deleted map'); };
    root.classes.add('TeamSpectator');
    tick();
    assert.equal(friendly.style.backgroundColor, colors.right);
    assert.equal(enemy.style.backgroundColor, colors.left);
});

test('exports native player resources and roster status without substituting unavailable data', () => {
    const name = label('', 'playerName', 'Amber');
    const healthFill = new Panel('HealthBar_Fill', [], [], {actuallayoutheight: 32});
    const player = new Panel('TopBarPlayer0', ['HealthVisible', 'UltimateUnlocked', 'UltimateCooldownReady', 'HasRejuvenator'], [
        label('', 'PlayerName', 'Amber'), panel('UltimateStatus'), panel('HealthBar', [], [
            new Panel('HealthBar_Contents', [], [healthFill], {actuallayoutheight: 48}),
        ]),
    ], {paneltype: 'CitadelHudTopBarPlayer'});
    const stackLabel = label('', 'bonusCounter', '×7');
    const ability = panel('', ['ability_container', 'Tier2', 'hasBonusCounter', 'uses_charges'], [
        label('', 'ability_name', 'Dash'), stackLabel, label('charges', '', '0'),
    ]);
    const item = panel('', ['ability_container', 'Tier3'], [label('', 'ability_name', 'Item')]);
    const gun = panel('', ['ability_element_gun'], [panel('ammo_panel', [], [
        label('', 'weapon_ammo', '0'), label('', 'weapon_ammo_max', ' / 18'),
    ])]);
    const fullCharge = charge(135, -28);
    const partialCharge = charge(166, -6.221711, ['charging']);
    const secondCharge = charge(197, -28);
    const dash = panel('', ['ability_element_charges', 'active'], [
        panel('charges_container', [], [secondCharge, fullCharge, partialCharge]),
    ]);
    const invisibility = panel('invisibility', ['is_invisible', 'invis_spotted']);
    const crosshair = panel('crosshair', ['view_is_in_eye'], [gun, dash]);
    const minimap = panel('minimap_persp');
    const top = panel('TopBar', [], [label('GameTime', '', '02:18'),
        panel('TeamFriendly', [], [panel('PlayersContainer', [], [player])]),
        panel('RejuvenatorFriendly', ['RejuvCount_2']),
    ]);
    const root = panel('Hud', ['TeamSpectator'], [top, minimap, crosshair,
        panel('spectate_target', [], [name]), panel('gameplay_hud_alive', [], [invisibility]),
        panel('health_and_abilities_container', [], [label('', 'currentHealthLabel', '123'), label('', 'totalHealthLabel', '200')]),
        panel('hud_signature', [], [ability]), panel('ActiveAbilitiesMenu', [], [item,
            panel('', ['ability_container','NoAbility']),
            panel('', ['ability_container'], [label('', 'ability_name', 'Second Item')]),
            panel('', ['ability_container','NoAbility'])]),
        panel('gold_and_ap_container', [], [label('hudCurGoldLabel', '', '9500'), label('hudDeathGoldLabel', '', '1\u202f720')]),
    ]);
    let now = 1000;
    let sample;
    const lines = [];
    vm.runInNewContext(script, {Date: {now: () => now}, $: {
        GetContextPanel: () => root, Schedule: (_, callback) => { sample = callback; }, Msg: value => lines.push(value),
    }});

    function tick(ms = 25) {
        now += ms;
        lines.length = 0;
        sample();
        const groups = new Map();
        const marker = '[DOA-TELEMETRY-PART] ';
        for (const line of lines.filter(value => value.startsWith(marker))) {
            const packet = JSON.parse(line.slice(marker.length));
            if (!groups.has(packet.sequence)) groups.set(packet.sequence, []);
            groups.get(packet.sequence)[packet.index] = packet.part;
        }
        return Object.fromEntries([...groups.values()].map(parts => JSON.parse(parts.join(''))).map(packet => [packet.kind, packet]));
    }

    tick();
    const {frame, roster} = tick();
    const fields = ['ammo', 'maxAmmo', 'stamina', 'maxStamina', 'invisible', 'invisibility', 'insecureSouls'];
    assert.deepEqual(Object.fromEntries(fields.map(key => [key, frame.selected[key]])), {
        ammo: 0, maxAmmo: 18, stamina: 2, maxStamina: 3, invisible: true, invisibility: 'spotted', insecureSouls: 1720,
    });
    assert.equal(frame.selected.abilitySlots[0].level, 2);
    assert.equal(frame.selected.abilitySlots[0].stacks, 7);
    assert.equal(frame.selected.abilitySlots[0].charges, 0);
    assert.equal(frame.selected.itemSlots[0].level, undefined);
    assert.deepEqual(frame.selected.itemSlots.map(slot => [slot.index,!!slot.empty]), [[0,false],[1,true],[2,false],[3,true]]);
    const first = roster.teams[0];
    assert.equal(first.players[0].hpPercent, 67);
    assert.deepEqual(first.players[0].ultimate, {unlocked: true, ready: true});
    assert.equal(first.players[0].rejuvenator, 'ready');
    assert.equal(first.rejuvenatorCharges, 2);

    fullCharge.classes.add('draining');
    ability.classes.delete('hasBonusCounter');
    secondCharge.FindChildTraverse('progress').style.clip = 'radial(50% 50%, 197deg, -0.0deg)';
    const next = tick(250).frame.selected;
    assert.equal(next.stamina, 0, 'all spent or recharging is a real zero');
    assert.equal(next.abilitySlots[0].stacks, undefined, 'hidden counters retain stale text in the game');
    fullCharge.classes.delete('draining');
    assert.equal(tick(250).frame.selected.stamina, 1, 'only the recharged sector counts as available');

    gun.classes.add('infinite_ammo');
    invisibility.classes.clear();
    partialCharge.FindChildTraverse('progress').style.clip = '';
    player.classes.delete('HealthVisible');
    player.classes.delete('UltimateCooldownReady');
    const later = tick(750);
    assert.equal(later.frame.selected.ammo, undefined);
    assert.equal(later.frame.selected.ammoInfinite, true);
    assert.equal(later.frame.selected.stamina, undefined);
    assert.equal(later.frame.selected.maxStamina, 3);
    assert.equal(later.frame.selected.invisible, false);
    assert.equal(later.roster.teams[0].players[0].hpPercent, 67, 'spectator HP does not depend on native bar opacity');
    assert.deepEqual(later.roster.teams[0].players[0].ultimate, {unlocked: true, ready: false});

    healthFill.actuallayoutheight = 48;
    assert.equal(tick(750).roster.teams[0].players[0].hpPercent, undefined, 'a hidden full-height bar has the stock default');
    healthFill.style.clip = 'rect(62.5%, 100%, 100%, 0%)';
    assert.equal(tick(750).roster.teams[0].players[0].hpPercent, 38, 'the visible portion takes priority over panel height');
    healthFill.style.clip = '';
    player.classes.add('HealthVisible');
    assert.equal(tick(750).roster.teams[0].players[0].hpPercent, 100, 'a visible full bar still reports 100 percent');
    player.classes.delete('HealthVisible');
    healthFill.actuallayoutheight = 0;
    assert.equal(tick(750).roster.teams[0].players[0].hpPercent, undefined, 'an unmeasured hidden bar is not zero HP');
    healthFill.actuallayoutheight = 32;
    root.classes.delete('TeamSpectator');
    assert.equal(tick(750).roster.teams[0].players[0].hpPercent, undefined, 'hidden bars stay private outside spectator mode');
    root.classes.add('TeamSpectator');

    const charges = dash.FindChildTraverse('charges_container');
    charges.children = [charge(135, -43.5), charge(181.5, -43.5)];
    const two = tick(250).frame.selected;
    assert.deepEqual([two.stamina, two.maxStamina], [2, 2]);
    charges.children = [charge(135, -20.25), charge(158.25, -20.25), charge(181.5, -0.4, ['charging']), charge(204.75, -0)];
    const four = tick(250).frame.selected;
    assert.deepEqual([four.stamina, four.maxStamina], [2, 4]);
    charges.children = [charge(10, -43.5), charge(56.5, -43.5)];
    assert.equal(tick(250).frame.selected.stamina, undefined, 'a different ring layout cannot report a false zero');

    const hpLabel = root.FindChildTraverse('health_and_abilities_container').FindChildrenWithClassTraverse('currentHealthLabel')[0];
    hpLabel.text = '—';
    const hpGap = tick(750);
    assert.equal(hpGap.frame, undefined, 'unmeasured HP is not a selected frame');
    assert.equal(hpGap.roster.teams[0].players[0].name, 'Amber', 'a missing HP label must not interrupt the roster');
    hpLabel.text = '123';
    const selected = tick(250).frame;
    player.classes.add('SpectatorTarget');
    name.text = 'awed>';
    player.FindChildrenWithClassTraverse('PlayerName')[0].text = 'awed><';
    tick(250);
    const decorated = tick(250).frame.selected;
    assert.equal(decorated.player, 'awed><');
    assert.equal(decorated.side, 2);
    assert.equal(decorated.hp, 123);
    name.text = 'Amber';
    player.FindChildrenWithClassTraverse('PlayerName')[0].text = 'Amber';
    tick(250);
    const returned = tick(250).frame;
    name.text = '';
    const nameGap = tick(750);
    assert.equal(nameGap.frame, undefined, 'the native spectator card still confirms the target; no false deselection');
    assert.equal(nameGap.roster.teams[0].players[0].name, 'Amber');
    name.text = 'Amber';
    assert.equal(tick(250).frame.selection, returned.selection, 'same camera resumes without incrementing selection');
    player.classes.add('Dead');
    name.text='';
    hpLabel.text='—';
    const dead=tick(750);
    assert.equal(dead.frame.selected.player,'Amber');
    assert.equal(dead.frame.selected.dead,true);
    assert.equal(dead.frame.selected.hp,undefined);
    assert.equal(dead.frame.directorReady,true);
    player.classes.delete('Dead');
    name.text='Amber';hpLabel.text='123';
    tick(250);

    player.classes.delete('SpectatorTarget');
    name.text = '';
    const free = tick(750);
    assert.equal(free.frame.selected, null, 'confirmed free camera clears immediately');
    assert.equal(free.roster.teams[0].players[0].name, 'Amber', 'the native roster also exists in free camera');
    const holder = panel('', ['map_button', 'player', 'team1', 'spectate', 'PlayerIsHoldingIdol'], [panel('HeldIdolImage')]);
    const dataFeed = panel('DataFeed', [], [panel('EventFeed')]);
    dataFeed.parent = root;
    root.children.push(dataFeed);
    holder.parent = minimap;
    minimap.children.push(holder);
    player.classes.add('SpectatorTarget');
    name.text = 'Amber';
    root.classes.add('TeamSpectator');
    tick(1000);
    tick(1000);
    const feed = dataFeed.FindChildTraverse('EventFeed');
    const urnRow = kind => new Panel('', [kind], [
        panel('KillerContainer', ['team_1'], [label('', 'killerInfo', 'Amber')]),
    ], {paneltype:'CitadelHudInfoFeed'});
    feed.children.push(urnRow('IdolPickedUp'));
    tick(1000);
    top.FindChildTraverse('GameTime').text = '02:25';
    const held = tick(1000).roster;
    assert.equal(held.teams[0].players[0].carryingUrn, true);
    assert.equal(held.teams[0].players[0].urnCarriedSeconds, 7);
    holder.classes.delete('PlayerIsHoldingIdol');
    assert.equal(tick(1000).roster.teams[0].players[0].carryingUrn, undefined);
    top.FindChildTraverse('GameTime').text = '02:26';
    feed.children.push(urnRow('IdolReturned'));
    const delivery = tick(1000)['world-feed-delta'];
    assert.equal(delivery.events.find(event => event.kind === 'urnDelivery').durationSeconds, 8,
        'delivery retains the pickup timestamp after the marker disappears');

    // A handoff before delivery and an unrelated spectator target. The last
    // held marker, not the current camera or first pickup, owns the delivery.
    holder.classes.add('PlayerIsHoldingIdol');
    feed.children.push(urnRow('IdolPickedUp'));
    tick(200);
    holder.classes.delete('PlayerIsHoldingIdol');
    tick(200);
    const second = panel('', ['map_button', 'player', 'team1', 'PlayerIsHoldingIdol'], [panel('HeldIdolImage')]);
    second.parent = minimap;
    minimap.children.push(second);
    const nextPickup = urnRow('IdolPickedUp');
    nextPickup.FindChildrenWithClassTraverse('killerInfo')[0].text = 'Courier';
    top.FindChildTraverse('GameTime').text = '02:30';
    feed.children.push(nextPickup);
    tick(150);
    top.FindChildTraverse('GameTime').text = '02:33';
    tick(150);
    second.classes.delete('PlayerIsHoldingIdol');
    tick(150);
    feed.children.push(new Panel('', ['IdolReturned', 'noKiller'], [], {paneltype:'CitadelHudInfoFeed'}));
    const transferred = tick(150)['world-feed-delta'].events[0];
    assert.deepEqual([transferred.actor, transferred.actorSide, transferred.durationSeconds], ['Courier',2,3]);
    const journal = tick(1600)['world-feed'];
    assert.equal(journal.events.find(e=>e.id===transferred.id).actor,'Courier');
    assert.equal(transferred.actorFromMarker,true);
    const late = feed.children.at(-1);
    late.classes.delete('noKiller');
    late.children.push(panel('KillerContainer', ['team_2'], [label('', 'killerInfo', 'Final courier')]));
    const corrected = tick(150)['world-feed-delta'].events[0];
    assert.deepEqual([corrected.id,corrected.at,corrected.actor,corrected.actorSide],
        [transferred.id,transferred.at,'Final courier',3]);
    assert.equal(corrected.actorFromMarker,undefined);
    assert.equal(corrected.durationSeconds,undefined);

    // A spectator can join in the middle of a carry. Two independent
    // selections on the held marker identify the carrier without a timer.
    holder.classes.add('PlayerIsHoldingIdol');
    tick(150);
    tick(150);
    name.text='';
    player.classes.delete('SpectatorTarget');
    holder.classes.delete('PlayerIsHoldingIdol');
    feed.children.push(new Panel('', ['IdolReturned', 'noKiller'], [], {paneltype:'CitadelHudInfoFeed'}));
    const joined = tick(150)['world-feed-delta'].events[0];
    assert.deepEqual([joined.actor,joined.actorSide,joined.durationSeconds],['Amber',2,undefined]);

    // Stock marker arrives on the tick *after* a pickup. There is no
    // spectator selection to help with this delivery.
    feed.children.push(urnRow('IdolPickedUp'));
    tick(150);
    holder.classes.add('PlayerIsHoldingIdol');
    tick(150);
    holder.classes.delete('PlayerIsHoldingIdol');
    feed.children.push(new Panel('', ['IdolReturned', 'noKiller'], [], {paneltype:'CitadelHudInfoFeed'}));
    const delayed = tick(150)['world-feed-delta'].events[0];
    assert.equal(delayed.actor,'Amber');

    holder.classes.add('PlayerIsHoldingIdol');
    feed.children.push(urnRow('IdolPickedUp'));
    tick(150);
    holder.classes.delete('PlayerIsHoldingIdol');
    second.classes.add('PlayerIsHoldingIdol');
    feed.children.push(new Panel('', ['IdolReturned', 'noKiller'], [], {paneltype:'CitadelHudInfoFeed'}));
    assert.equal(tick(150)['world-feed-delta'].events[0].actor,null,'changed marker invalidates the previous owner');
    second.classes.delete('PlayerIsHoldingIdol');
    name.text='Amber';
    player.classes.add('SpectatorTarget');
    tick(250);
    tick(250);
    const twin = new Panel('TopBarPlayer1', ['SpectatorTarget'], [label('', 'PlayerName', 'Amber')],
        {paneltype:'CitadelHudTopBarPlayer'});
    const enemy = panel('TeamEnemy', [], [panel('PlayersContainer', [], [twin])]);
    enemy.parent = top;
    top.children.push(enemy);
    player.classes.delete('SpectatorTarget');
    const transition = tick(250).frame;
    assert.equal(transition?.switching, true, 'same nickname on opposite side is a new camera');
    hpLabel.text = '88';
    const newTarget = tick(250).frame.selected;
    assert.equal(newTarget.side, 3);
    assert.equal(newTarget.hp, 88);

});

test('selected soul resources and roster totals follow the current visible HUD on reconnect', () => {
    const makeHud = (name, total, insecure, visible = true) => {
        const row = new Panel('TopBarPlayer0', [], [
            label('', 'PlayerName', name),
            label('', 'SoulsValue', total),
        ], {paneltype: 'CitadelHudTopBarPlayer'});
        return new Panel('Hud', ['TeamSpectator'], [
            panel('CitadelHudQuickbuy', [], [panel('QuickbuyNext', [], [label('ModName', '', 'Swift Striker')])]),
            panel('TopBar', [], [label('GameTime', '', '15:30'),
                panel('TeamFriendly', [], [panel('PlayersContainer', [], [row])])]),
            panel('minimap_persp'),
            panel('spectate_target', [], [label('', 'playerName', name)]),
            panel('health_and_abilities_container', [], [
                label('', 'currentHealthLabel', '123'), label('', 'totalHealthLabel', '200'),
            ]),
            panel('gold_and_ap_container', [], [
                label('hudCurGoldLabel', '', '9999'),
                panel('CurrentGoldAmount', [], [label('hudCurGoldLabel', '', '1,234')]),
                label('', 'hudDeathGoldLabel', insecure),
            ]),
        ], {visible});
    };
    const root = panel('Base', [], [
        makeHud('Old', '20k', '999', false),
        makeHud('Shy', '12.5k', '1,720'),
    ]);
    let now = 1000, sample;
    const lines = [];
    vm.runInNewContext(script, {Date: {now: () => now}, $: {
        GetContextPanel: () => root, Schedule: (_, callback) => { sample = callback; }, Msg: value => lines.push(value),
    }});
    function tick() {
        now += 250;
        lines.length = 0;
        sample();
        const groups = new Map();
        const marker = '[DOA-TELEMETRY-PART] ';
        for (const line of lines.filter(value => value.startsWith(marker))) {
            const pkt = JSON.parse(line.slice(marker.length));
            if (!groups.has(pkt.sequence)) groups.set(pkt.sequence, []);
            groups.get(pkt.sequence)[pkt.index] = pkt.part;
        }
        return Object.fromEntries([...groups.values()].map(parts => JSON.parse(parts.join(''))).map(packet => [packet.kind, packet]));
    }
    tick();
    let {frame, roster} = tick();
    assert.equal(frame.selected.player, 'Shy');
    assert.equal(frame.selected.insecureSouls, 1720);
    assert.equal(frame.selected.spendableSouls, 1234);
    assert.equal(frame.selected.quickBuy.name, 'Swift Striker');
    root.children[1].FindChildTraverse('QuickbuyNext').visible = false;
    assert.equal(tick().frame.selected.quickBuy, undefined);
    const balance = root.children[1].FindChildTraverse('CurrentGoldAmount').FindChildTraverse('hudCurGoldLabel');
    balance.text = '0';
    assert.equal(tick().frame.selected.spendableSouls, 0);
    balance.text = '—';
    assert.equal(tick().frame.selected.spendableSouls, undefined);
    assert.equal(roster.teams[0].players[0].souls, '12.5k');
    root.children[1].FindChildTraverse('gold_and_ap_container').FindChildrenWithClassTraverse('hudDeathGoldLabel')[0].text = '—';
    assert.equal(tick().frame.selected.insecureSouls, undefined, 'missing value is not an invented zero');
    root.children[1].FindChildTraverse('gold_and_ap_container').FindChildrenWithClassTraverse('hudDeathGoldLabel')[0].text = '0';
    assert.equal(tick().frame.selected.insecureSouls, 0, 'confirmed zero remains available');
});

test('postgame counters require the matching scoreboard, ignore rounded damage and old match panels', () => {
    const row = panel('', ['PlayerRow'], [
        label('PlayerName','','test'),label('HeroName','','Pocket'),label('KillsValue','','11'),
        label('DeathsValue','','1'),label('AssistsValue','','14'),label('PlayerDmgValue','','16k'),
        label('ObjDmgValue','','11,028'),label('SoulsValue','','26k')
    ]);
    const player = panel('', ['Player','MVP_Rank1'], [row]);
    const scroll = panel('', ['ScoreboardScrollContainer'], [
        panel('Team1', [], [panel('TeamPlayers', [], [player])]),panel('Team2', [], [])
    ]);
    const board = new Panel('', [], [scroll], {paneltype:'CitadelPostGameScoreboardNew'});
    const root = panel('Hud', [], [board]);
    let game='153644200';
    const read = vm.runInNewContext(fs.readFileSync(path.join(__dirname,'../observer_assist/panorama/spectator_slots.js'),'utf8')
        + '\n' + script.slice(script.indexOf('function terminalPlayers('),script.indexOf('function selectedResources('))
        + '\nterminalPlayers', {root,encode:JSON.stringify,visibleMap:()=>true,matchIdentity:game,
            $:{Localize: token=>token==='{s:match_id}'?game:token}});
    const [p]=read(null,game);
    assert.deepEqual([p.kills,p.deaths,p.assists,p.objectiveDamage],[11,1,14,11028]);
    assert.equal(p.heroDamage,undefined);
    assert.equal(p.netWorth,undefined);
    assert.equal(p.boardMatchId,game);
    assert.equal(p.mvpRank,1);
    player.BHasClass = cls=>['Player','MVP_Rank2'].includes(cls);
    assert.equal(read(null,game)[0].mvpRank,2);
    player.BHasClass = cls=>['Player','MVP_Rank3','MVP_Rank1'].includes(cls);
    assert.equal(read(null,game)[0].mvpRank,undefined);
    game='999';
    assert.equal(read(null,'153644200'),undefined);
});
