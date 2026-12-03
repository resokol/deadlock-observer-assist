from observer_assist.game_icons import aliases, definitions, resolve_image, string_token, item_tier


def test_ids_match_real_broadcast_entities():
    assert string_token('upgrade_cold_front') == 1976391348
    assert string_token('ability_sleep_dagger') == 2948410412
    assert string_token('upgrade_improved_spirit') == 968099481


def test_vpk_image_paths_and_localized_names_are_resolved_without_guessing():
    texture = 'panorama/images/heroes/nurse_sm_psd.vtex_c'
    vector = 'panorama/images/hud/icons/icon_speed.vsvg_c'
    assert resolve_image('file://{images}/heroes/nurse_sm.psd', {texture}, {}) == texture
    assert resolve_image('file://{images}/hud/icons/icon_speed.svg', {vector}, {}) == vector
    assert resolve_image('file:///C:/test.png', set(), {}) is None
    assert aliases('#|f|#Сестра Харроу') == 'сестра харроу'
    assert 'hero_nurse' in definitions('{\n\thero_nurse = \n\t{\n\t\tm_HeroID = 87\n\t}\n}')


def test_server_exposes_only_the_generated_icon_resources(tmp_path):
    import json
    from urllib.error import HTTPError
    from urllib.request import urlopen

    import pytest
    from observer_assist.hud_packages import HudPackages
    from observer_assist.panorama_hud_mode import PanoramaTelemetryServer

    cache = tmp_path / 'icons'
    cache.mkdir()
    filename = 'icons-aabbccddeeff1122.webp'
    (cache / 'catalog.json').write_text(json.dumps({'image': filename}))
    (cache / filename).write_bytes(b'fixture image')
    (cache / 'private.txt').write_text('extra file')
    server = PanoramaTelemetryServer(0, HudPackages(tmp_path / 'HUDs'), game_icons=cache)
    try:
        with urlopen(server.url + '/game-icons/catalog.json', timeout=2) as response:
            assert json.load(response)['image'] == filename
        with urlopen(server.url + '/game-icons/' + filename, timeout=2) as response:
            assert response.headers.get_content_type() == 'image/webp'
        with pytest.raises(HTTPError) as exc:
            urlopen(server.url + '/game-icons/private.txt', timeout=2)
        assert exc.value.code == 404
    finally:
        server.close()

def test_item_tier_reads_numeric_or_quoted_definition():
    assert item_tier('\t\tm_iItemTier = 2\n') == 2
    assert item_tier('\t\tm_iItemTier = "4"\n') == 4
    assert item_tier('\t\tm_iItemTier = "EModTier_5"\n') == 5
    assert item_tier('\t\tm_iItemTier = 12\n') is None
    assert item_tier('\t\tother = 1\n') is None


def test_economy_uses_installed_item_category_and_price_per_tier():
    from observer_assist.game_icons import item_economy
    fields = ('\t\tm_eAbilityType = "EAbilityType_Item"\n'
              '\t\tm_eItemSlotType = "EItemSlotType_Armor"\n'
              '\t\tm_iItemTier = "EModTier_2"\n')
    defs = {'upgrade_alpha': fields, 'unknown': fields.replace('EItemSlotType_Armor', 'UNKNOWN')}
    prices = '\tm_nItemPricePerTier = \n\t[\n\t\t0, 300, 920,\n\t]'
    assert item_economy(defs, prices) == {str(string_token('upgrade_alpha')): {'category': 'vitality', 'cost': 920}}
    assert item_economy(defs, '') == {}


def test_bridge_powerup_art_uses_four_stock_minimap_vectors():
    # Native hud_minimap.css supplies these distinct icons; the modifier HUD
    # uses one generic powerup icon for all four kinds.
    from observer_assist.game_icons import BRIDGE_BUFF_ICONS
    assert BRIDGE_BUFF_ICONS == {
        'gun': 'panorama/images/minimap/powerup_weapon.vsvg_c',
        'survival': 'panorama/images/minimap/powerup_health.vsvg_c',
        'casting': 'panorama/images/minimap/powerup_magic.vsvg_c',
        'movement': 'panorama/images/minimap/powerup_movement.vsvg_c',
    }
