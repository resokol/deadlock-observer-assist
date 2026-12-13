(function () {
    const root = $.GetContextPanel();
    const hideDefaultLogo = false;
    let previous = '';
    let hiddenLogo = null;
    let savedOpacity = '';

    function defaultLogo() {
        let owner = root;
        for (let i = 0; i < 12 && owner.GetParent?.()?.IsValid?.(); i++) owner = owner.GetParent();
        if (owner.GetAttributeString?.('doa_ingame_hud', '0') === '1') return null;
        const status = root.FindChildTraverse('ClientStatus');
        const defaultStatus = status && status.FindChildTraverse('DefaultStatus');
        if (!defaultStatus) return null;
        for (let panel = defaultStatus; panel; panel = panel.GetParent()) {
            if (panel.BHasClass('InEscapeMenu') || panel.BHasClass('SettingsVisible') || panel.BHasClass('InHideout')) {
                return null;
            }
        }
        const icons = defaultStatus.FindChildrenWithClassTraverse('GameLogoIcon');
        return icons.length === 1 && icons[0].IsValid() ? icons[0] : null;
    }

    function updateLogo() {
        const icon = defaultLogo();
        if (icon === hiddenLogo) return;
        if (hiddenLogo && hiddenLogo.IsValid()) {
            if (!savedOpacity && hiddenLogo.ClearPropertyFromCode) hiddenLogo.ClearPropertyFromCode('opacity');
            else hiddenLogo.style.opacity = savedOpacity;
        }
        hiddenLogo = icon;
        if (icon) {
            savedOpacity = icon.style.opacity || '';
            icon.style.opacity = '0.0';
        }
    }

    function sample() {
        if (!root.IsValid()) return;
        const label = root.FindChildTraverse('ClientServerDebugStats');
        const numbers = label && typeof label.text === 'string' &&
            label.text.match(/\b[1-9][0-9]{7,19}\b/g);
        const matchId = numbers && numbers.length === 1 ? numbers[0] : '';
        // Publish exact native debug identity on the common ancestor for
        // the sibling health sampler. The console marker stays for old clients.
        let common=root;
        for (let i=0; i<12; i++) {
            const parent=common.GetParent?.();
            if (!parent || !parent.IsValid?.()) break;
            common=parent;
        }
        if (common.GetAttributeString?.('doa_match_id','')!==matchId)
            common.SetAttributeString?.('doa_match_id',matchId);
        if (matchId !== previous) {
            previous = matchId;
            $.Msg('[DOA-MATCH-ID] ' + matchId);
        }
        $.Schedule(0.5, sample);
        if (hideDefaultLogo) updateLogo();
    }
    $.Schedule(0.5, sample);
})();
