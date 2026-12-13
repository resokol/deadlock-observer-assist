"""Verified Panorama selectors, relative to their owning panel.

Keep an allowlist here. HUD archives can only request predefined controls,
never inject selectors or code into the game's Panorama environment.
"""
OPTIONAL_SWITCHES = {
    'showAbilityRanks': 'Уровни способностей',
    'showAmmo': 'Боезапас',
    'showBuffs': 'Усиления с моста',
    'showUrn': 'Урна и время переноса',
    'showStreaks': 'Серии убийств',
    'showTournament': 'Название турнира',
    'showEconomyLead': 'Преимущество по душам',
    'showStealth': 'Невидимость',
    'showRespawn': 'Таймер возрождения',
    'showItemTiers': 'Уровни предметов',
}

# @card resolves in all twelve native slots. A dot denotes a CSS class.
# Ordinary selectors address only a single scoped ID. Never unhide a whole
# parent for a disabled label, or it will cover still-enabled custom parts.
STOCK_PARTS = {
    'showClock': ('TopBar', '.GameClock'),
    'showTeamSouls': ('TopBar', '.TeamNetworth'),
    'showTeamKills': ('TopBar', '.TeamKills'),
    'showTeamRejuvenators': ('TopBar', 'RejuvenatorFriendly', 'RejuvenatorEnemy'),
    'showStructures': ('TopBar', 'ObjectivesMap'),
    'showMidBossTimer': ('TopBar', 'RejuvenatorTimer'),
    'showRiftTimer': ('TopBar', 'KothCashInMeter'),
    'showRoster': ('TopBar', 'TeamsContainer'),
    'showRosterNames': ('@card', '.PlayerName'),
    'showRosterHealth': ('@card', 'HealthBar'),
    'showRosterKda': ('@card', 'KDAContainer'),
    'showRosterSouls': ('@card', '.SoulsValueContainer'),
    'showRosterUltimates': ('@card', 'UltimateStatus'),
    'showRejuvenators': ('@card', '.Rejuvenator'),
    'showRespawn': ('@card', '.RespawnContainer'),
    'showStreaks': ('@card', 'KillStreakContainer'),
    'showRegen': ('health_and_abilities_container', '.healthRegenContainer'),
    'showProtection': ('health_and_abilities_container', 'HudShieldsContainer', '.shieldNumbersContainer',
                       'shield_bar', 'shield_bar_2'),
    'showPlayerName': ('spectate_bar', '.playerName'),
    'showPlayerLevel': ('gold_and_ap_container', 'PlayerLevelContainer'),
    'showPlayerSouls': ('gold_and_ap_container', 'hudGoldContainer'),
    'showInvestment': ('hudActivePlayerStats', 'WeaponBarGraph', 'VitalityBarGraph', 'SpiritBarGraph'),
    'showStealth': ('gameplay_hud_alive', 'invisibility'),
    'showAmmo': ('crosshair', 'ammo_panel'),
    'showStamina': ('crosshair', '.ability_element_charges'),
    'showAbilityRanks': ('hud_signature', '.readOnlyPip', '.abilityLevelPip'),
}
# These effects depend on the game renderer and have no corresponding data
# in the observer packet. Retain the game's own timing and conditional display.
NATIVE_EFFECTS = {
    'keepModifiers': ('health_and_abilities_container', 'hud_modifier_icons', 'hud_held',
                      'RecentHealContainer', 'RecentDamageContainer'),
    'keepLeftStatus': ('LowerLeft', 'StatusEffects'),
    'keepStatuses': ('Hud', 'hud_modifiers', 'hud_aura_modifiers', '.under_reticle',
                     'silenced_screen_effect', 'stunned_screen_effect', 'ModifierMessages',
                     'disabled_container', 'whiteout_screen_effect', 'scope_screen_effect',
                     'low_health_screen_effect'),
    'keepHeroMeters': ('Hud', 'ability_resource', 'ability_interrupt_panel', 'cast_failed_box',
                       'out_of_ammo_label', 'low_ammo_label', 'out_of_mana_label'),
    'keepPendingHealth': ('health_and_abilities_container', 'pending_incoming_heal',
                          'pending_incoming_damage', 'ratking_armor_bar', 'RejuvenatorContainer'),
}
PART_KEYS = tuple(STOCK_PARTS) + tuple(NATIVE_EFFECTS) + ('showCrosshair', 'showNativeDamageNumbers')


def add_stock_parts(script, elements):
    """Apply the same scoped resolver to existing and newly built manager VPKs."""
    import json
    selected = [path for option, path in {**STOCK_PARTS, **NATIVE_EFFECTS}.items()
                # The sampler already retains the entire crosshair branch.
                # Keeping individual descendants would hide their siblings.
                if elements.get(option) is True and path[0] != 'crosshair']
    # hud_event_indicator.xml owns the floating Value labels. Match every
    # damage type regardless of crit, distance, batching or selected weapon.
    hook = b'const desired = new Set(hide);'
    if 'showNativeDamageNumbers' in elements and script.count(hook) == 1:
        script = script.replace(hook, b'''
        const indicators = hud.FindChildTraverse('HudEventIndicatorsPanel');
        if (validPanel(indicators)) {
            const enabled = nativeHudOptions?.elements?.showNativeDamageNumbers === true;
            // Leave the empty host ready for the first hit between sampler ticks.
            if (enabled && wantsMinimapOnly) show.push(indicators);
            for (const box of indicators.FindChildrenWithClassTraverse?.('HudIndicatorContainer') || []) {
                if (!validPanel(box)) continue;
                const row = box.GetParent();
                if (!validPanel(row) || row === indicators || !validPanel(box.FindChildTraverse('Value'))) continue;
                const damage = !['healing','heal','gold','gold_small','deny','modifier','xp'].some(cls => row.BHasClass(cls))
                    && ['damage','bullet_damage_new','ability_damage_new','melee_damage_new','pure_damage_new',
                        'crit','luckyshot','cumulative','cumulative_final'].some(cls => row.BHasClass(cls));
                if (damage ? !enabled : wantsMinimapOnly && enabled) hide.push(row);
            }
        }
        ''' + hook, 1)
    if elements.get('showNativeDamageNumbers') is True and b'const wantsMinimapOnly = true;' in script:
        begin = b'if (wantsMinimapOnly && validPanel(damageImpact)'
        end = b'const nativeObjectives = updateNativeObjectives('
        if script.count(begin) == script.count(end) == 1 and script.index(begin) < script.index(end):
            script = script[:script.index(begin)] + b'''
        if (wantsMinimapOnly && validPanel(damageImpact) && damageImpact.paneltype === 'CitadelDamageImpact') {
            show.push(damageImpact);
            for (const row of damageImpact.FindChildrenWithClassTraverse?.('damageImpactInstance') || []) {
                if (!validPanel(row)) continue;
                for (let i=0; i<row.GetChildCount(); ++i) {
                    const child = row.GetChild(i);
                    if (validPanel(child) && (['heroBadge', 'KillAssistContainer'].includes(child.id) ||
                        ['healthBarContainer', 'bulletShieldBarContainer', 'techShieldBarContainer',
                         'statusEffectDisplay'].some(cls => child.BHasClass(cls)))) hide.push(child);
                }
            }
        }
        ''' + script[script.index(end):]
        if script.count(hook) == 1:
            script = script.replace(hook, b'''
        if (wantsMinimapOnly) {
            const anchors = new Set();
            for (const bar of hud.FindChildrenWithClassTraverse?.('UnitHealthbarContainer') || []) {
                if (!validPanel(bar) || bar.id !== 'UnitHealthbar') continue;
                const anchor = bar.GetParent();
                if (anchor?.id !== 'UnitHealthbarsContainer' || anchor.GetParent()?.id !== 'InfoHealthContainer' ||
                    anchor.GetParent().GetParent()?.id !== 'UnitStatus' || anchors.has(anchor)) continue;
                anchors.add(anchor);
                // Keep the actual attachment panel at native opacity. Its
                // siblings (shields) are masked by the normal ancestor walk.
                show.push(bar);
                for (let i=0; i<bar.GetChildCount(); ++i) {
                    const child = bar.GetChild(i);
                    if (validPanel(child) && ['UnitHealthbarInner','UnitHealthbarLines'].includes(child.id))
                        hide.push(child);
                }
            }
        }
        ''' + hook, 1)
    if not selected and elements.get('showCrosshair') is not False:
        return script
    marker = b'function doaNativeHudPanels(hud, minimap, options) {'
    if script.count(marker) != 1:
        raise ValueError('Пакет Panorama не поддерживает выбор отдельных элементов HUD.')
    # The helper is installed in managed graphics packs only. Resolve after
    # every native layout change, without retaining panel handles across maps.
    wrapper = b'''function doaNativeHudPanels(hud, minimap, options, reticleScopes) {
    const {show, hide} = doaBaseHudPanels(hud, minimap, options);
    if (!hud || !options) return {show,hide};
    // The reticle shares its owner with ammo, stamina, status and ability
    // indicators. Hide only the sight geometry, including hero-specific dots.
    if (options.elements?.showCrosshair === false) {
        const scopes = reticleScopes || [hud.FindChildTraverse('crosshair')];
        for (const scope of scopes) {
            if (!scope?.IsValid()) continue;
            for (const cls of ['dot_bits', 'gun_crosshair']) {
                for (const part of scope.FindChildrenWithClassTraverse(cls)) {
                    if (part?.IsValid()) hide.push(part);
                }
            }
        }
    }
    const selected = ''' + json.dumps(selected, separators=(',', ':')).encode() + b''';
    const keep = new Set(show);
    const top = hud.FindChildTraverse('TopBar');
    const cards = [];
    if (top?.IsValid() && selected.some(path => path[0] === '@card')) {
        for (const id of ['TeamFriendly','TeamEnemy']) {
            const slots = top.FindChildTraverse(id)?.FindChildTraverse('PlayersContainer');
            if (!slots?.IsValid()) continue;
            for (let i=0; i<slots.GetChildCount(); ++i) {
                const card = slots.GetChild(i);
                if (card?.IsValid() && card.paneltype === 'CitadelHudTopBarPlayer') cards.push(card);
            }
        }
    }
    for (const [scope,...parts] of selected) {
        const owners = scope === '@card' ? cards :
            [scope === 'Hud' ? hud : scope === 'TopBar' ? top : hud.FindChildTraverse(scope)];
        for (const owner of owners) {
            if (!owner?.IsValid()) continue;
            for (const part of parts) {
                const nodes = part[0] === '.' ? owner.FindChildrenWithClassTraverse(part.slice(1)) :
                    [owner.FindChildTraverse(part)];
                for (const node of nodes) if (node?.IsValid()) keep.add(node);
            }
        }
    }
    // Normal mode also needs a path through explicitly hidden ancestors.
    // Keep siblings outside these ancestors exactly as the operator set them.
    const path = new Set(keep);
    for (const node of keep) {
        for (let p=node.GetParent(); p && p!==hud && !path.has(p); p=p.GetParent()) path.add(p);
    }
    const hidden = new Set();
    function exclude(node) {
        if (keep.has(node)) return;
        if (!path.has(node)) { hidden.add(node); return; }
        for (let i=0; i<node.GetChildCount(); ++i) {
            const child=node.GetChild(i);
            if (child?.IsValid()) exclude(child);
        }
    }
    for (const node of hide) exclude(node);
    return {show:[...keep], hide:[...hidden]};
}
function doaBaseHudPanels(hud, minimap, options) {'''
    return script.replace(marker, wrapper, 1)
