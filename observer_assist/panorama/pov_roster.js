// Independent read-only spectator roster. It does not depend on the health,
// scoreboard, minimap geometry, game clock or any custom graphics logic.
(function () {
    // Standalone positions mod may use the live roster interface of HUD Manager 0.4.77.
    const useHudMatchId = false;
    const root = $.GetContextPanel();
    const session = 'pov-' + Date.now().toString(36) + '-' + Math.random().toString(36).slice(2, 10);
    let sequence = 0;
    let lastState = '', lastStateAt = 0, candidate = null;
    const valid = p => !!p && typeof p.IsValid === 'function' && p.IsValid();
    function parents(panel) {
        const result = [];
        for (let i = 0; valid(panel) && i < 24; i++, panel = panel.GetParent?.()) result.push(panel);
        return result;
    }
    function visible(panel) {
        return valid(panel) && parents(panel).every(p => p.visible !== false);
    }
    function findVisible(container, id) {
        const direct = container?.FindChildTraverse?.(id);
        if (visible(direct)) return direct;
        // A reconnect can temporarily leave a hidden old HUD tree. Search
        // only the native context, never a hidden or unrelated interface.
        const stack = [container];
        for (let visited = 0; stack.length && visited < 2048; visited++) {
            const panel = stack.pop();
            if (!visible(panel)) continue;
            if (panel.id === id) return panel;
            for (let n = panel.GetChildCount?.() || 0; n > 0; n--) stack.push(panel.GetChild(n-1));
        }
        return null;
    }
    function identity() {
        const ancestors = parents(root);
        // The metadata sampler may store the exact match on an intermediate
        // common ancestor, not necessarily the outermost Panorama panel.
        const shared = new Set();
        for (const panel of ancestors) {
            const value = panel.GetAttributeString?.('doa_match_id','');
            if (typeof value === 'string' && /^[1-9][0-9]{7,19}$/.test(value)) shared.add(value);
        }
        if (shared.size > 1) return false;
        for (const panel of ancestors) {
            const label = panel.FindChildTraverse?.('ClientServerDebugStats');
            if (label && typeof label.text === 'string') {
                const ids = label.text.match(/\b[1-9][0-9]{7,19}\b/g);
                if (ids && ids.length === 1) return shared.size && !shared.has(ids[0]) ? false : ids[0];
            }
        }
        return shared.size === 1 ? [...shared][0] : null;
    }
    function currentTopBar(hud, minimap) {
        // Prefer a native sibling of the current minimap, rather than an
        // obsolete TopBar retained earlier in the tree after reconnect.
        for (const panel of parents(minimap)) {
            const candidates = [];
            for (let i=0; i<(panel.GetChildCount?.() || 0); i++) {
                const child=panel.GetChild(i);
                if (child?.id==='TopBar' && visible(child)) candidates.push(child);
            }
            if (candidates.length>1) return null;
            if (candidates.length===1) return candidates[0];
            if (panel===hud) break;
        }
        return findVisible(hud,'TopBar');
    }
    function playerName(card) {
        const labels = [...(card.FindChildrenWithClassTraverse?.('PlayerName') || [])];
        const byId = card.FindChildTraverse?.('PlayerName');
        if (byId) labels.push(byId);
        const texts = items => new Set(items.map(label => label?.text?.trim?.())
            .filter(name => name && name.length <= 160 && !/^\{[^}]+\}$/.test(name)));
        const shown = texts(labels.filter(label => label && label.visible !== false));
        const names = shown.size ? shown : texts(labels);
        return names.size === 1 ? [...names][0] : '';
    }
    function field(panel, key) {
        const direct = panel?.FindChildTraverse?.(key);
        const labels = panel?.FindChildrenWithClassTraverse?.(key) || [];
        const values = new Set([direct, ...labels].map(p => p?.text?.trim?.())
            .filter(value => value && value.length <= 160 && !/^\{[^}]+\}$/.test(value)));
        return values.size === 1 ? [...values][0] : undefined;
    }
    function cardStats(card) {
        const result = {};
        const objective = doaObjectiveDamage(card);
        if (objective !== undefined) result.objectiveDamage = objective;
        const hero = field(card, 'HeroName');
        if (hero) result.hero = hero;
        const souls = field(card, 'SoulsValue');
        if (souls) result.souls = souls;
        for (const [key,label] of [['level','HeroLevelLabel'], ['kills','kills'], ['deaths','deaths'], ['assists','assists']]) {
            const text = field(card,label);
            if (/^\d{1,7}$/.test(text)) result[key] = Number(text);
        }
        return result;
    }
    let previousMatch, lifecycle = 0;
    let lastLive = null;
    function standaloneEnd(hud, end, now) {
        const matchId = identity();
        if (!lastLive || lastLive.hud !== hud || now - lastLive.seen > 15000 ||
            matchId === false || (matchId && matchId !== lastLive.matchId)) {
            lastLive = null;
            return;
        }
        const amber = end.BHasClass('Team1Victory');
        const sapphire = end.BHasClass('Team2Victory');
        packet({version:1, stream:session, sampledAt:now, kind:'match-end', matchEnded:true,
            finalEvidence:'native-visible-match-end',
            ...(lastLive.matchId ? {matchId:lastLive.matchId, matchLifecycle:lifecycle} : {}),
            ...(lastLive.clock ? {gameClock:lastLive.clock} : {}),
            ...(amber !== sapphire ? {winningSide:amber ? 2 : 3} : {})}, '[DOA-TELEMETRY-PART] ');
        lastLive.seen = now;
    }
    function encode(value) {
        return JSON.stringify(value).replace(/[^\x20-\x7e]/g,
            c => '\\u' + c.charCodeAt(0).toString(16).padStart(4,'0'));
    }
    function state(reason, now, count = 0) {
        if (lastState !== reason + ':' + count || now-lastStateAt >= 2500) {
            lastState = reason + ':' + count; lastStateAt = now;
            $.Msg('[DOA-POV-STATUS] ' + encode({version:1,stream:session,sampledAt:now,reason,players:count}));
        }
    }
    function packet(value, marker) {
        const payload = encode(value), size = 500, total = Math.ceil(payload.length/size);
        if (total > 36) return;
        sequence++;
        for (let index=0;index<total;index++)
            $.Msg(marker + encode({session,sequence,index,total,part:payload.slice(index*size,(index+1)*size)}));
    }
    function sample() {
        if (!valid(root)) return;
        const now = Date.now();
        try {
            const hud = root.id === 'Hud' ? root : (findVisible(root,'Hud') || root);
            const minimap = findVisible(hud,'minimap_persp');
            const top = currentTopBar(hud,minimap);
            const context = [...parents(top),...parents(minimap),...parents(hud)];
            const end = hud.FindChildTraverse?.('MatchEnd');
            const inHideout = context.some(p=>p.BHasClass?.('InHideout'));
            if (!inHideout && visible(end) && end.BHasClass?.('ShowMatchEnd') && end.BHasClass?.('MatchFinished')) {
                if (useHudMatchId && end.paneltype === 'CitadelHudMatchEnd') standaloneEnd(hud, end, now);
                candidate=null; state('match_ended',now); return;
            }
            if (!context.some(p=>p.BHasClass?.('TeamSpectator')) || inHideout) {
                lastLive=null; candidate=null; state('not_spectator',now); return;
            }
            const matchId=identity();
            if (lastLive && (lastLive.hud !== hud || (matchId !== null && lastLive.matchId !== matchId))) lastLive = null;
            if (matchId === false || (!matchId && !useHudMatchId)) {candidate=null;state('waiting_match_id',now);return;}
            if (!top) {candidate=null;state('waiting_topbar',now);return;}
            const focused=[];
            const teams=[[2,'Friendly'],[3,'Enemy']].map(([side,relation])=>{
                const cards=doaSpectatorCards(top.FindChildTraverse?.('Team'+relation));
                const players=[];
                for (const [index,card] of cards.entries()) {
                    if (!valid(card)) continue;
                    const name=playerName(card);
                    if (!name || name.length>160 || /^\{[^}]+\}$/.test(name)) continue;
                    const portrait=card.FindChildTraverse?.('HeroImageArea') || card;
                    let coord;
                    try {const pos=portrait.GetPositionWithinWindow?.();coord=pos?.x ?? pos?.[0];} catch (_) {}
                    players.push({...(useHudMatchId ? cardStats(card) : {}),name,cameraSlot: (side===2?0:6)+index+1,
                                  ...(Number.isFinite(coord)?{portraitX:coord}:{})});
                    if (card.BHasClass?.('SpectatorTarget')) focused.push({player:name,side});
                }
                return {side,players,cardCount:cards.length};
            });
            const count=teams.reduce((n,t)=>n+t.players.length,0);
            if (teams.some(t=>t.cardCount!==6 || t.players.length!==6)) {
                const detail = teams.map(t => [t.cardCount, t.players.length]);
                if (lastState !== 'incomplete_roster:' + count || now-lastStateAt >= 2500)
                    $.Msg('[DOA-POV-CARDS] ' + JSON.stringify({cardsAndNames:detail}));
                candidate=null;state('incomplete_roster',now,count);return;
            }
            // Require two coherent observations of the same exact match,
            // so a single transitional panel never publishes a lineup.
            const shape=JSON.stringify([matchId,teams.map(t=>t.players.map(p=>p.name))]);
            if (candidate!==shape) {lastLive=null;candidate=shape;state('confirming_roster',now,count);return;}
            state('live',now,12);
            const roster = {version:1,stream:session,sampledAt:now,
                teams:teams.map(({side,players})=>({side,players})),
                selected:focused.length===1?focused[0]:{}};
            if (matchId) {
                packet({...roster,matchId}, '[DOA-POV-ROSTER-PART] ');
            }
            if (useHudMatchId) {
                if (previousMatch !== matchId) { previousMatch = matchId; lifecycle++; }
                const clock = field(top, 'GameTime') || field(hud, 'GameTime');
                lastLive = {hud, matchId, seen:now, clock:/^\d{1,4}:[0-5]\d$/.test(clock) ? clock : null};
                packet({...roster,kind:'roster',nativeMatchLive:true,matchEnded:false,
                    ...(matchId ? {matchId,matchLifecycle:lifecycle} : {}),
                    ...(/^\d{1,4}:[0-5]\d$/.test(clock) ? {gameClock:clock} : {})}, '[DOA-TELEMETRY-PART] ');
            }
        } catch (error) {
            candidate=null; state('sampler_error',now);
        } finally { $.Schedule(0.75,sample); }
    }
    $.Schedule(0.75,sample);
})();
