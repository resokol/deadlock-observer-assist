// The scoreboard can open after base_hud has gone away. This read-only
// overlay outlives it. Never take a Match ID from the current host here.
(function () {
    const root = $.GetContextPanel();
    let previous = '', sent = 0;

    function visible(panel) {
        if (!panel) return false;
        for (; panel; panel = panel.GetParent?.())
            if (!panel.IsValid?.() || panel.visible === false) return false;
        return true;
    }

    function variable(panel, token) {
        try {
            const value = $.Localize?.(token, panel)?.trim();
            return value && value !== token && !/^\{[^}]+\}$/.test(value) ? value : '';
        } catch (_) { return ''; }
    }

    function matchId(screen) {
        const label = screen.FindChildTraverse('MatchID');
        if (!label) return;
        const ids = new Set(label.text?.match?.(/\b[1-9]\d{7,19}\b/g) || []);
        for (const owner of [label, screen]) {
            for (const token of ['{s:match_id}', '{i:match_id}']) {
                const value = variable(owner, token);
                if (/^[1-9]\d{7,19}$/.test(value)) ids.add(value);
            }
        }
        if (ids.size === 1) return [...ids][0];
    }

    function playerName(panel) {
        if (!visible(panel)) return;
        // CitadelUserName may render into its own child label.
        const names = new Set();
        function read(node, depth) {
            if (node.visible === false) return;
            const text = node.text?.trim?.();
            if (text && text.length <= 160 && !/^\{[^}]+\}$/.test(text)) names.add(text);
            if (depth) for (const child of node.Children?.() || []) read(child, depth - 1);
        }
        read(panel, 3);
        if (names.size === 1) return [...names][0];
    }

    function award(screen) {
        if (!visible(screen)) return;
        let name, heroId;
        if (screen.paneltype === 'CitadelPostGameProgressMVP') {
            // Hero spotlight and honorable mentions are siblings. Only this
            // named control belongs to the single player awarded the trophy.
            name = playerName(screen.FindChildTraverse('MVPPlayerName'));
        } else if (['Team1Screen', 'Team2Screen', 'ScoreboardScreen'].includes(screen.id)) {
            const rows = screen.FindChildrenWithClassTraverse('MVP_Rank1').filter(visible);
            if (rows.length !== 1) return;
            const row = rows[0];
            if (!row.BHasClass('Player') || row.BHasClass('MVP_Rank2') || row.BHasClass('MVP_Rank3')) return;
            name = playerName(row.FindChildTraverse('PlayerName')) || variable(row, '{s:player_name}');
            const hero = variable(row, '{i:hero_id}');
            if (/^[1-9]\d{0,6}$/.test(hero)) heroId = Number(hero);
        }
        if (!name || name.length > 160) return;
        const id = matchId(screen);
        if (id) return {matchId: id, name, heroId};
    }

    function sample() {
        if (!root.IsValid()) return;
        $.Schedule(0.5, sample);
        try {
            let tree = root;
            for (let i = 0; i < 12 && tree.GetParent?.()?.IsValid?.(); i++) tree = tree.GetParent();
            const candidates = tree.FindChildrenWithClassTraverse('PostGameScreen').map(award).filter(Boolean);
            const first = candidates.find(c => c.heroId) || candidates[0];
            if (!first || candidates.some(c => c.matchId !== first.matchId || c.name !== first.name ||
                    (c.heroId && c.heroId !== first.heroId))) {
                previous = '';
                return;
            }
            // Let old labels clear during a page change. Repeat once for a
            // native end event arriving just after the first stable reading.
            const key = JSON.stringify(first);
            if (previous !== key) { previous = key; sent = 0; return; }
            if (sent++ < 2)
                $.Msg('[DOA-POSTGAME-MVP] ' + JSON.stringify({version: 1, sampledAt: Date.now(), ...first}));
        } catch (_) { previous = ''; }
    }
    $.Schedule(0.5, sample);
})();
