// Read only the current spectator's panels. A missing or ambiguous panel is
// not a zero. Do not retain panel objects across camera or map changes.
function doaHeroReadings(hud) {
    const output = {};
    try {
        const owner = hud.FindChildTraverse('ability_resource');
        if (owner?.IsValid() && owner.visible !== false) {
            const boxes = owner.FindChildrenWithClassTraverse('resource_container')
                .filter(p => p.IsValid() && p.visible !== false);
            const box = boxes.length === 1 ? boxes[0] : null;
            const kind = ['rage', 'heat', 'ink', 'blood'].find(k => box?.BHasClass(k));
            if (kind) {
                const label = box.FindChildTraverse(kind === 'blood' ? 'resource_available_visible' : 'resource_available');
                const values = /^(\d{1,7})(?:\s*\/\s*(\d{1,7}))?$/.exec(label?.text?.trim());
                if (values) {
                    const current = Number(values[1]), maximum = Number(values[2]);
                    if (maximum > 0 && current <= maximum) output.heroResource = {kind,current,maximum};
                    else if (kind === 'blood' && !values[2]) output.heroResource = {kind,current};
                }
            }
        }
        // Only the four original signature positions have a known fourth
        // slot. The list emitted by older releases omits empty slots.
        const panel = hud.FindChildTraverse('hud_signature');
        const slots = panel?.FindChildrenWithClassTraverse('ability_container');
        const ult = slots?.length === 4 ? slots[3] : null;
        if (ult?.IsValid() && ult.visible !== false && ult.BHasClass('cooling_down') &&
                !['NoAbility','active','toggled_on','channeling'].some(c => ult.BHasClass(c))) {
            const labels = ult.FindChildrenWithClassTraverse('cooldown_timer');
            const value = labels.length === 1 ? labels[0].text?.trim() : '';
            if (/^\d{1,3}(?:[.,]\d{1,2})?$/.test(value)) {
                const cooldown = Number(value.replace(',', '.'));
                if (cooldown > 0) output.ultimate = {cooldown};
            }
        }
    } catch (_) {} // A destroyed optional panel must never interrupt the roster.
    return output;
}
