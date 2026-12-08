// Independent read-only spectator roster. It does not depend on the health,
// scoreboard, minimap geometry, game clock or any custom graphics logic.
(function () {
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
        for (const panel of parents(root)) {
            const label = panel.FindChildTraverse?.('ClientServerDebugStats');
            if (label && typeof label.text === 'string') {
                const ids = label.text.match(/\b[1-9][0-9]{7,19}\b/g);
                if (ids && ids.length === 1) return ids[0];
            }
        }
        const ancestors = parents(root);
        const value = ancestors[ancestors.length-1]?.GetAttributeString?.('doa_match_id','');
        return typeof value === 'string' && /^[1-9][0-9]{7,19}$/.test(value) ? value : null;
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
    function packet(value) {
        const payload = encode(value), size = 500, total = Math.ceil(payload.length/size);
        if (total > 36) return;
        sequence++;
        for (let index=0;index<total;index++)
            $.Msg('[DOA-POV-ROSTER-PART] ' + encode({session,sequence,index,total,part:payload.slice(index*size,(index+1)*size)}));
    }
    function sample() {
        if (!valid(root)) return;
        const now = Date.now();
        try {
            const hud = root.id === 'Hud' ? root : (findVisible(root,'Hud') || root);
            const top = findVisible(hud,'TopBar');
            const minimap = hud.FindChildTraverse?.('minimap_persp');
            const context = [...parents(top),...parents(minimap),...parents(hud)];
            if (!context.some(p=>p.BHasClass?.('TeamSpectator')) || context.some(p=>p.BHasClass?.('InHideout'))) {
                candidate=null; state('not_spectator',now); return;
            }
            const end = hud.FindChildTraverse?.('MatchEnd');
            if (visible(end) && end.BHasClass?.('ShowMatchEnd') && end.BHasClass?.('MatchFinished')) {
                candidate=null; state('match_ended',now); return;
            }
            const matchId=identity();
            if (!matchId) {candidate=null;state('waiting_match_id',now);return;}
            if (!top) {candidate=null;state('waiting_topbar',now);return;}
            const focused=[];
            const teams=[[2,'Friendly'],[3,'Enemy']].map(([side,relation])=>{
                const cards=doaSpectatorCards(top.FindChildTraverse?.('Team'+relation));
                const players=[];
                for (const [index,card] of cards.entries()) {
                    if (!valid(card)) continue;
                    const labels=card.FindChildrenWithClassTraverse?.('PlayerName') || [];
                    const name=labels.length===1 && typeof labels[0].text==='string' ? labels[0].text.trim() : '';
                    if (!name || name.length>160 || /^\{[^}]+\}$/.test(name)) continue;
                    const portrait=card.FindChildTraverse?.('HeroImageArea') || card;
                    let coord;
                    try {const pos=portrait.GetPositionWithinWindow?.();coord=pos?.x ?? pos?.[0];} catch (_) {}
                    players.push({name,cameraSlot: (side===2?0:6)+index+1,
                                  ...(Number.isFinite(coord)?{portraitX:coord}:{})});
                    if (card.BHasClass?.('SpectatorTarget')) focused.push({player:name,side});
                }
                return {side,players,cardCount:cards.length};
            });
            const count=teams.reduce((n,t)=>n+t.players.length,0);
            if (teams.some(t=>t.cardCount!==6 || t.players.length!==6)) {
                candidate=null;state('incomplete_roster',now,count);return;
            }
            // Require two coherent observations of the same exact match,
            // so a single transitional panel never publishes a lineup.
            const shape=JSON.stringify([matchId,teams.map(t=>t.players.map(p=>p.name))]);
            if (candidate!==shape) {candidate=shape;state('confirming_roster',now,count);return;}
            state('live',now,12);
            packet({version:1,stream:session,matchId,sampledAt:now,teams:teams.map(({side,players})=>({side,players})),
                    selected:focused.length===1?focused[0]:{}});
        } catch (error) {
            candidate=null; state('sampler_error',now);
        } finally { $.Schedule(0.75,sample); }
    }
    $.Schedule(0.75,sample);
})();
