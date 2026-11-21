(function () {
    const root = $.GetContextPanel();
    let previousPlayer = '';
    let selectedPlayer = '';
    let selectedDetails = {};
    let selection = 0;
    $.Msg('[DOA-PANORAMA] sampler loaded');
    const wantsMinimapOnly = false;
    let hidden = [];
    let appliedMap = null;
    let appliedPause = null;
    let lastRoster = 0;
    let lastFrame = 0;
    let lastFrameKey = '';
    let sequence = 0;
    const session = Date.now().toString(36) + '-' + Math.random().toString(36).slice(2, 10);
    let rift = null;
    let riftMap = null;
    let riftSequence = 0;
    let nextRiftCheck = 0;
    let lastRiftPacket = 0;
    let midBoss = null;
    let dataFeed = null;
    let bossSequence = 0;
    let claimSequence = 0;
    let nextBossCheck = 0;
    let lastBossPacket = 0;
    let bossFeedEntries = new Map();
    const spentRejuvenators = {2: new Set(), 3: new Set()};
    let reportedError = false;
    const sampleInterval = 0.025;

    function restoreHud() {
        const wasHidden = hidden.length > 0;
        for (const { panel, opacity } of hidden) {
            if (panel.IsValid()) panel.style.opacity = opacity;
        }
        hidden = [];
        appliedMap = null;
        appliedPause = null;
        if (wasHidden) $.Msg('[DOA-PANORAMA] HUD restored');
    }

    function updateHud(minimap, observing) {
        if (!observing || !wantsMinimapOnly || !minimap) {
            if (hidden.length) restoreHud();
            return;
        }
        // PregameCountdown has another PausedGameContainer before the actual match pause.
        const pause = appliedPause?.IsValid() ? appliedPause :
            root.FindChildTraverse('PausedInfo')?.FindChildTraverse('PausedGameContainer') ?? null;
        if (appliedMap === minimap && appliedPause === pause) return;
        if (hidden.length) restoreHud();
        const hud = root.id === 'Hud' ? root : (root.FindChildTraverse('Hud') || root);
        const keep = new Set();
        const parents = new Set();
        for (const target of [minimap, pause]) {
            if (!target) continue;
            const path = [];
            let node = target;
            for (let i = 0; node && node !== hud && i < 32; i += 1) {
                path.push(node);
                node = node.GetParent();
            }
            if (node !== hud) {
                if (target === minimap) return;
                continue;
            }
            for (const child of path) {
                keep.add(child);
                parents.add(child.GetParent());
            }
        }
        for (const parent of parents) {
            if (parent === minimap || parent === pause) continue;
            for (let index = 0; index < parent.GetChildCount(); index += 1) {
                const panel = parent.GetChild(index);
                if (!panel || !panel.IsValid() || keep.has(panel)) continue;
                hidden.push({ panel, opacity: panel.style.opacity || '' });
                panel.style.opacity = '0.0';
            }
        }
        appliedMap = minimap;
        appliedPause = pause;
        $.Msg('[DOA-PANORAMA] minimap-only applied; hidden=' + hidden.length + '; pause=' + keep.has(pause));
    }

    function firstLabel(parent, className) {
        if (!parent || !parent.IsValid()) return null;
        const labels = parent.FindChildrenWithClassTraverse(className);
        return labels.length === 1 ? labels[0] : null;
    }

    function labelText(label) {
        if (!label || typeof label.text !== 'string') return null;
        const text = label.text.trim();
        return text && !/^\{[^}]+\}$/.test(text) ? text.slice(0, 160) : null;
    }

    function readNumber(label) {
        const text = (labelText(label) || '').replace(/[\s\u00a0\u202f]/g, '');
        if (!/^\/?\d{1,7}$/.test(text)) return null;
        return Number(text.replace('/', ''));
    }

    function encode(value) {
        return JSON.stringify(value)
            .replace(/[^\x20-\x7e]/g, character => '\\u' + character.charCodeAt(0).toString(16).padStart(4, '0'));
    }

    function logJson(marker, value) {
        $.Msg(marker + encode(value));
    }

    function isSpectating(minimap) {
        for (let panel = minimap; panel; panel = panel.GetParent()) {
            if (panel.BHasClass('TeamSpectator')) return true;
        }
        return false;
    }

    function riftPhase(minimap) {
        if (!isSpectating(minimap)) return null;
        let active = 0;
        let warning = 0;
        for (const point of minimap.FindChildrenWithClassTraverse('capture_point')) {
            if (!point.IsValid() || point.visible === false || !point.BHasClass('map_button')) continue;
            if (point.BHasClass('koth_warning')) warning += 1;
            else if (point.BHasClass('active')) active += 1;
        }
        if (active === 1) return 'spawned';
        return !active && warning === 1 ? 'warning' : null;
    }

    function feedActor(row, top) {
        const actor = row.FindChildTraverse('KillerContainer');
        if (!actor) return null;
        const name = labelText(firstLabel(actor, 'killerInfo'));
        const amber = actor.BHasClass('team_1');
        const sapphire = actor.BHasClass('team_2');
        const sideFromClass = amber !== sapphire ? (amber ? 2 : 3) : null;
        const matches = [];
        if (name) {
            for (const [side, relation] of [[2, 'Friendly'], [3, 'Enemy']]) {
                const cards = doaSpectatorCards(top.FindChildTraverse('Team' + relation));
                for (const card of cards) {
                    if (labelText(firstLabel(card, 'PlayerName')) === name) matches.push(side);
                }
            }
        }
        const exact = matches.length === 1 ? matches[0] : null;
        if (exact && sideFromClass && exact !== sideFromClass) return null;
        const side = sideFromClass ?? exact;
        return side ? { side, name, uniqueOnSide: matches.filter(match => match === side).length === 1 } : null;
    }

    function newMidBoss() {
        return { id: session + ':boss:' + ++bossSequence, killedBy: null, killedAt: null, claimedBy: null, claimedAt: null };
    }

    function publishMidBoss(now) {
        logJson('[DOA-TELEMETRY] ', { version: 1, kind: 'midboss', stream: session, midBoss });
        lastBossPacket = now;
    }

    function updateMidBoss(minimap, top, now) {
        if (now < nextBossCheck) return;
        nextBossCheck = now + 100;
        const feed = top && minimap?.IsValid() && isSpectating(minimap) ? root.FindChildTraverse('DataFeed') : null;
        const sameFeed = !!feed && feed === dataFeed;
        let changed = !sameFeed && !!midBoss;
        if (!sameFeed) {
            dataFeed = feed;
            midBoss = null;
            bossFeedEntries.clear();
            for (const spent of Object.values(spentRejuvenators)) spent.clear();
        }
        if (feed?.IsValid()) {
            const currentEntries = new Map();
            for (const [className, event] of [['midBoss', 'killed'], ['isRejuvenatorPickup', 'claimed'], ['isRejuvenatorUsed', 'spent']]) {
                const fresh = [];
                for (const row of feed.FindChildrenWithClassTraverse(className)) {
                    if (!row.IsValid() || !['CitadelHudInfoFeed', 'CitadelHudBossKilled'].includes(row.paneltype)) continue;
                    if (event === 'killed' && !row.BHasClass('bossDied')) continue;
                    const actor = feedActor(row, top);
                    if (!actor) continue;
                    const signature = JSON.stringify([event, actor.side, actor.name]);
                    currentEntries.set(row, signature);
                    if (bossFeedEntries.get(row) !== signature) fresh.push(actor);
                }
                if (event === 'spent') {
                    for (const actor of fresh) {
                        if (actor.uniqueOnSide) spentRejuvenators[actor.side].add(actor.name);
                    }
                } else if (event === 'killed' && fresh.length === 1) {
                    midBoss = newMidBoss();
                    midBoss.killedBy = fresh[0].side;
                    midBoss.killedAt = sameFeed ? now : null;
                    changed = true;
                } else if (event === 'claimed' && (sameFeed || fresh.length === 1)) {
                    for (const {side} of fresh) {
                        midBoss ??= newMidBoss();
                        midBoss.claimedBy = side;
                        midBoss.claimedAt = sameFeed ? now : null;
                        midBoss.claimId = session + ':claim:' + ++claimSequence;
                        spentRejuvenators[side].clear();
                        publishMidBoss(now);
                        changed = false;
                    }
                }
            }
            bossFeedEntries = currentEntries;
        }
        if (changed || midBoss && now - lastBossPacket >= 500) publishMidBoss(now);
    }

    function updateRift(minimap, top, now) {
        if (now < nextRiftCheck) return;
        nextRiftCheck = now + 100;
        const phase = top && minimap?.IsValid() ? riftPhase(minimap) : null;
        const sameMap = minimap === riftMap;
        riftMap = minimap;
        if (!rift && !phase) return;
        const changed = !sameMap || rift?.phase !== phase;
        if (changed) {
            const witnessed = sameMap && rift?.phase === 'warning' && phase === 'spawned';
            rift = phase ? {
                id: witnessed ? rift.id : session + ':' + ++riftSequence,
                phase,
                spawnedAt: witnessed ? now : null,
                gameClock: labelText(top.FindChildTraverse('GameTime')),
            } : null;
        }
        if (changed || now - lastRiftPacket >= 500) {
            logJson('[DOA-TELEMETRY] ', { version: 1, kind: 'rift', stream: session, rift });
            lastRiftPacket = now;
        }
    }

    function logTelemetry(value) {
        const payload = encode(value);
        const length = 650;
        const total = Math.ceil(payload.length / length);
        if (total > 36) return;
        sequence += 1;
        for (let index = 0; index < total; index += 1) {
            logJson('[DOA-TELEMETRY-PART] ', {
                session, sequence, index, total, part: payload.slice(index * length, (index + 1) * length),
            });
        }
    }

    function playerRows(team, side) {
        const result = [];
        for (const row of doaSpectatorCards(team)) {
            const name = labelText(firstLabel(row, 'PlayerName'));
            if (!name) continue;
            const ready = row.BHasClass?.('HasRejuvenator') || row.BHasClass?.('HasRebirthAndRejuv');
            const rejuvenator = spentRejuvenators[side].has(name) ? 'spent' : ready ? 'ready' : null;
            result.push({
                name,
                hero: labelText(firstLabel(row, 'HeroName')),
                souls: labelText(row.FindChildTraverse('SoulsValue')),
                level: readNumber(firstLabel(row, 'HeroLevelLabel')),
                kills: readNumber(firstLabel(row, 'kills')),
                deaths: readNumber(firstLabel(row, 'deaths')),
                assists: readNumber(firstLabel(row, 'assists')),
                respawn: labelText(firstLabel(row, 'RespawnTimer')),
                ...(rejuvenator ? {rejuvenator} : {}),
            });
        }
        return result;
    }

    function visibleLabels(panel, count) {
        const result = [];
        if (!panel) return result;
        const pending = [panel];
        for (let seen = 0; pending.length && seen < 150 && result.length < count; seen += 1) {
            const child = pending.pop();
            if (!child || !child.IsValid() || child.visible === false) continue;
            if (child.paneltype === 'Label') {
                const text = labelText(child);
                if (text) result.push({ id: child.id || null, text });
                continue;
            }
            for (let i = child.GetChildCount() - 1; i >= 0; i -= 1) pending.push(child.GetChild(i));
        }
        return result;
    }

    function abilitySlots(panel, limit) {
        if (!panel) return [];
        const result = [];
        const slots = panel.FindChildrenWithClassTraverse('ability_container');
        for (const slot of slots) {
            if (result.length >= limit) break;
            if (!slot.IsValid() || slot.visible === false || slot.BHasClass?.('NoAbility')) continue;
            const name = labelText(firstLabel(slot, 'ability_name'));
            const keyboard = labelText(slot.FindChildTraverse('KeyboardLetter'));
            // Panorama keeps the last timer text when the native CSS hides it.
            const showingCooldown = slot.BHasClass?.('cooling_down') &&
                !['active', 'toggled_on', 'channeling'].some(state => slot.BHasClass(state));
            const text = showingCooldown ? labelText(firstLabel(slot, 'cooldown_timer')) : null;
            const seconds = text && /^\d{1,3}(?:[.,]\d{1,2})?$/.test(text) ? Number(text.replace(',', '.')) : null;
            let image = null;
            const artwork = slot.FindChildTraverse('ability_image');
            if (artwork) {
                try {
                    const source = typeof artwork.GetImage === 'function' ? artwork.GetImage() : artwork.src;
                    if (typeof source === 'string' && source.length < 240) image = source;
                } catch (_) {}
            }
            if (name || keyboard || image || seconds > 0) {
                result.push({ name, key: keyboard, cooldown: seconds, image });
            }
        }
        return result;
    }

    function publishRoster(top) {
        const teams = [[2, 'Friendly'], [3, 'Enemy']].map(([side, relation]) => {
            const team = top.FindChildTraverse('Team' + relation);
            const score = top.FindChildTraverse('TeamScore' + relation);
            const netWorth = labelText(firstLabel(score, 'ScoreLabel'));
            return {
                side,
                netWorth: netWorth ? netWorth.replace(/<[^>]+>/g, '').trim() : null,
                kills: readNumber(firstLabel(top, relation + 'Kills')),
                players: playerRows(team, side),
            };
        });
        logTelemetry({
            version: 1,
            kind: 'roster',
            stream: session,
            gameClock: labelText(top.FindChildTraverse('GameTime')),
            midBossTimer: labelText(top.FindChildTraverse('MidbossTimerLabel')),
            teams,
        });
    }

    function publishFrame(top, selected, now, switching = false) {
        const gameClock = labelText(top?.FindChildTraverse('GameTime'));
        const frameKey = JSON.stringify([gameClock, selected, switching]);
        if (frameKey === lastFrameKey && now - lastFrame < 250) return;
        logTelemetry({ version: 1, kind: 'frame', stream: session, selection,
                       sampledAt: now, gameClock, selected, ...(switching ? {switching} : {}) });
        lastFrameKey = frameKey;
        lastFrame = now;
    }

    function sample() {
        if (!root.IsValid()) return;
        try {
            const target = root.FindChildTraverse('spectate_target');
            const playerLabel = firstLabel(target, 'playerName');
            const player = labelText(playerLabel) || '';
            const minimap = root.FindChildTraverse('minimap_persp');
            const health = root.FindChildTraverse('health_and_abilities_container');
            const hp = readNumber(firstLabel(health, 'currentHealthLabel'));
            const maxHp = readNumber(firstLabel(health, 'totalHealthLabel'));
            const top = root.FindChildTraverse('TopBar');
            const now = Date.now();
            updateRift(minimap, top, now);
            updateMidBoss(minimap, top, now);
            if (player !== previousPlayer && (selectedPlayer || !player)) {
                // The spectator name can change before the health and loadout panels settle.
                selectedPlayer = '';
                publishFrame(top, null, now, !!player);
                if (!player) lastRoster = 0;
            }
            if (top && player && player === previousPlayer && hp !== null && maxHp > 0) {
                const switched = player !== selectedPlayer;
                const refreshRoster = !lastRoster || now - lastRoster >= 750;
                if (switched) {
                    selectedPlayer = player;
                    selection += 1;
                }
                const abilities = root.FindChildTraverse('hud_signature');
                const items = root.FindChildTraverse('ActiveAbilitiesMenu');
                if (switched || refreshRoster) {
                    selectedDetails = {
                        abilities: visibleLabels(abilities, 16),
                        items: visibleLabels(items, 16),
                    };
                }
                const selected = {
                    player, hp, maxHp,
                    regen: labelText(firstLabel(health, 'healthRegenLabel')),
                    bulletShield: visibleLabels(health.FindChildTraverse('BulletShieldNumbers'), 2),
                    techShield: visibleLabels(health.FindChildTraverse('TechShieldNumbers'), 2),
                    abilitySlots: abilitySlots(abilities, 8),
                    itemSlots: abilitySlots(items, 8),
                    ...selectedDetails,
                };
                if (!lastRoster) {
                    publishRoster(top);
                    lastRoster = now;
                }
                publishFrame(top, selected, now);
                if (refreshRoster && lastRoster !== now) {
                    publishRoster(top);
                    lastRoster = now;
                }
            } else if (top && !player && midBoss && (!lastRoster || now - lastRoster >= 750)) {
                publishRoster(top);
                lastRoster = now;
            }
            previousPlayer = player;
            updateHud(minimap, !!player);
        } catch (error) {
            previousPlayer = '';
            if (hidden.length) restoreHud();
            if (!reportedError) {
                reportedError = true;
                $.Msg('[DOA-PANORAMA] sampler diagnostic: ' + String(error));
            }
        }
        $.Schedule(sampleInterval, sample);
    }

    $.Schedule(sampleInterval, sample);
})();
