import json
import os
import time
from functools import partial
from ipaddress import IPv4Interface
from pathlib import Path
from runpy import run_path
from types import SimpleNamespace
from unittest.mock import Mock
from urllib.request import urlopen

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import pytest
from PySide6.QtCore import QRect, QSettings, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget

from observer_assist import minimap_local, panorama_mount, steam, win32
from observer_assist.capture import WindowSnapshot
from observer_assist.hud_desktop import screen_id
from observer_assist.hud_library import PlayerAliasesDialog
from observer_assist.hud_manager import HudManager
from observer_assist.match_stats import StatsLanServer
from observer_assist.panorama_health import MinimapMarker, PanoramaHealthLog
from observer_assist.panorama_hud_mode import PanoramaTelemetryServer
from observer_assist.profile import Rect


@pytest.mark.parametrize('selective', [False, True])
def test_every_manager_launch_enables_console_log(monkeypatch, tmp_path, selective):
    exe = tmp_path / 'Steam Client' / 'steam.exe'
    start = Mock()
    monkeypatch.setattr(steam, 'sys', SimpleNamespace(platform='win32'))
    monkeypatch.setattr(steam, 'find_steam', lambda: exe)
    monkeypatch.setattr(steam, 'find_deadlock_citadel', lambda: tmp_path)
    mount = Mock(return_value=tmp_path / 'pak88_dir.vpk')
    monkeypatch.setattr(panorama_mount, 'mount', mount)
    monkeypatch.delenv('LOCALAPPDATA', raising=False)
    monkeypatch.setattr(steam, 'is_deadlock_running', lambda: False)
    monkeypatch.setattr(steam.subprocess, 'Popen', start)

    steam.launch_deadlock(selective)

    start.assert_called_once_with([str(exe), '-applaunch', '1422450', '-condebug'], cwd=exe.parent)
    assert mount.called is selective


def test_already_running_game_is_left_alone(monkeypatch):
    monkeypatch.setattr(steam, 'sys', SimpleNamespace(platform='win32'))
    monkeypatch.setattr(steam, 'is_deadlock_running', lambda: True)
    start = Mock()
    monkeypatch.setattr(steam.subprocess, 'Popen', start)

    with pytest.raises(RuntimeError, match='уже запущен'):
        steam.launch_deadlock(True)

    start.assert_not_called()


@pytest.mark.parametrize('selective, label, pack', [
    (False, 'overlay', 'normal-overlay.vpk'),
    (True, 'replace', 'minimap-replace.vpk'),
    (True, 'local', 'minimap-local.vpk'),
    (True, 'replace', 'minimap-logo-replace.vpk'),
    (True, 'local', 'minimap-logo-local.vpk'),
    (False, 'local', 'normal-local.vpk'),
    (True, 'local', 'minimap-logo-fast-local.vpk'),
    (True, 'off', 'minimap-logo-fast.vpk'),
    (True, 'local', 'minimap-logo-fast-pause-local.vpk'),
    (True, 'off', 'minimap-logo-fast-pause.vpk'),
    (True, 'local', 'minimap-logo-fast-pause-rift-local.vpk'),
    (True, 'local', 'minimap-logo-fast-pause-rift-midboss-local.vpk'),
    (False, 'off', 'normal-fast-rift.vpk'),
    (False, 'off', 'normal-fast-rift-midboss.vpk'),
    (False, 'off', 'normal-fast.vpk'),
    (False, 'overlay', 'normal-fast-overlay.vpk'),
])
def test_launch_mounts_the_number_variant_and_can_restore_it(monkeypatch, tmp_path, selective, label, pack):
    normal = tmp_path / 'normal.vpk'
    normal.write_bytes(b'normal')
    (tmp_path / pack).write_bytes(b'custom')
    (tmp_path / 'gameinfo.gi').write_text('GameInfo { FileSystem { SearchPaths { Mod citadel Write citadel Game citadel/addons Game citadel } } }')
    mounted = tmp_path / 'addons' / 'pak88_dir.vpk'
    mounted.parent.mkdir()
    if '-midboss' in pack:
        (tmp_path / pack.replace('-midboss', '')).write_bytes(b'legacy')
        mounted.write_bytes(b'legacy')
    elif '-rift' in pack:
        (tmp_path / pack.replace('-rift', '')).write_bytes(b'legacy')
        mounted.write_bytes(b'legacy')
    elif '-pause' in pack:
        (tmp_path / pack.replace('-pause', '')).write_bytes(b'legacy')
        mounted.write_bytes(b'legacy')
    elif '-fast' in pack and pack != 'normal-fast.vpk':
        (tmp_path / pack.replace('-fast', '')).write_bytes(b'legacy')
        mounted.write_bytes(b'legacy')
    elif pack.startswith('minimap-logo-') and '-fast' not in pack:
        (tmp_path / pack.replace('-logo', '')).write_bytes(b'legacy')
        mounted.write_bytes(b'legacy')
    else:
        mounted.write_bytes(b'normal')
    steam_path = tmp_path / 'steam.exe'
    start = Mock()
    monkeypatch.setattr(panorama_mount, 'packs', lambda: (normal, tmp_path / 'minimap.vpk'))
    monkeypatch.setattr(steam, 'sys', SimpleNamespace(platform='win32'))
    monkeypatch.setattr(steam, 'find_steam', lambda: steam_path)
    monkeypatch.setattr(steam, 'find_deadlock_citadel', lambda: tmp_path)
    monkeypatch.setattr(steam, 'is_deadlock_running', lambda: False)
    monkeypatch.setattr(steam.subprocess, 'Popen', start)
    monkeypatch.setattr(steam.subprocess, 'DETACHED_PROCESS', 8, raising=False)
    monkeypatch.setenv('LOCALAPPDATA', str(tmp_path))

    steam.launch_deadlock(selective, panorama_health=True, minimap_numbers=label)

    assert mounted.read_bytes() == b'custom'
    watch_args = start.call_args_list[0].args[0][-2:]
    assert watch_args == [str(mounted), pack + '|' + panorama_mount._file_id(mounted)]
    assert start.call_args_list[1].args[0] == [str(steam_path), '-applaunch', '1422450', '-condebug']
    panorama_mount.restore(mounted, 'minimap-overlay.vpk')
    assert mounted.read_bytes() == b'custom'
    panorama_mount.restore(mounted, watch_args[1])
    assert not mounted.exists()


@pytest.mark.parametrize('origin', ['cache', 'older-release'])
def test_release_replaces_known_old_panorama_pack_with_current_bundle(monkeypatch, tmp_path, origin):
    monkeypatch.setenv('LOCALAPPDATA', str(tmp_path))
    root = tmp_path / 'bundles'
    current = root / '0.4.0'
    legacy = tmp_path / 'DeadlockHUDManager' / 'Panorama' if origin == 'cache' else root / '0.3.3'
    for directory in (current, legacy):
        directory.mkdir(parents=True)
    (current / 'normal.vpk').write_bytes(b'current normal')
    (current / 'minimap-logo-fast-pause-rift-midboss-local.vpk').write_bytes(b'current minimap')
    (legacy / 'normal.vpk').write_bytes(b'older normal')
    (legacy / 'minimap-logo-fast-pause-rift-local.vpk').write_bytes(b'older minimap')
    (tmp_path / 'gameinfo.gi').write_text('GameInfo { FileSystem { SearchPaths { Mod citadel Write citadel Game citadel/addons Game citadel } } }')
    mounted = tmp_path / 'addons' / 'pak88_dir.vpk'
    mounted.parent.mkdir()
    mounted.write_bytes(b'older minimap')
    monkeypatch.setattr(panorama_mount, '_release_directory', lambda: root)
    monkeypatch.setattr(panorama_mount, 'packs', lambda: (current / 'normal.vpk', current / 'minimap.vpk'))
    monkeypatch.setattr(panorama_mount.subprocess, 'Popen', Mock())
    monkeypatch.setattr(panorama_mount.subprocess, 'DETACHED_PROCESS', 8, raising=False)

    panorama_mount.mount(tmp_path, numbers='local')
    assert mounted.read_bytes() == b'current minimap'
    panorama_mount.restore(mounted, 'minimap-logo-fast-pause-rift-midboss-local.vpk')
    assert not mounted.exists()

    mounted.write_bytes(b'unowned mod')
    with pytest.raises(RuntimeError):
        panorama_mount.mount(tmp_path, numbers='local')
    assert mounted.read_bytes() == b'unowned mod'


@pytest.fixture
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def settings(tmp_path):
    return QSettings(str(tmp_path / 'manager.ini'), QSettings.Format.IniFormat)


@pytest.mark.parametrize('release', [None, ({'version': '0.4.11'}, None, None)])
def test_help_is_always_accessible_and_reuses_modeless_dialog(app, settings, tmp_path, monkeypatch, release):
    from observer_assist.hud_help import SetupHelpDialog
    from observer_assist.release_ui import ReleaseControls

    monkeypatch.setattr(ReleaseControls, '_check', Mock())
    manager = HudManager(settings=settings, hud_directory=tmp_path / 'huds', release=release)
    manager.resize(600, 500)
    manager.show()
    app.processEvents()
    try:
        assert manager.help_button.isVisible()
        assert manager.help_button.isEnabled()
        manager.help_button.click()
        app.processEvents()
        dialog = manager._help_dialog
        assert dialog.isVisible()
        assert not dialog.isModal()
        assert dialog.parent() is manager
        assert dialog.instructions.isReadOnly()
        assert dialog.instructions.horizontalScrollBar().maximum() == 0
        assert 'Mod Manager' in dialog.instructions.toPlainText()
        assert '-condebug' in dialog.instructions.toPlainText()
        for language in ('en','ru'):
            dialog.set_language(language)
            text=dialog.instructions.toPlainText()
            assert 'game/citadel/gameinfo.gi' in text and 'SearchPaths' in text
            for line in ('Mod   citadel','Write citadel','Game  citadel/addons','Game  citadel','Game  core'):
                assert line in text
        dialog.close()
        assert not dialog.isVisible()
        manager.help_button.click()
        assert manager._help_dialog is dialog
        assert dialog.isVisible()
        assert manager.findChildren(SetupHelpDialog) == [dialog]
        manager.close()
        assert not dialog.isVisible()
    finally:
        manager.close()


def test_monitor_picker_applies_without_restart_and_restores_selection(app, settings, tmp_path):
    manager = HudManager(settings=settings, hud_directory=tmp_path / 'huds')
    screen = screen_id(app.screens()[0])
    overlay = Mock()
    manager._desktop_hud = overlay
    try:
        picker = manager.hud_library.desktop_monitor
        assert picker.currentData() == ''
        picker.setCurrentIndex(picker.findData(screen))
        overlay.set_monitor.assert_called_once_with(screen)
        assert settings.value('desktopHudMonitor') == screen
    finally:
        manager.close()
    reopened = HudManager(settings=settings, hud_directory=tmp_path / 'huds')
    try:
        assert reopened.hud_library.desktop_monitor.currentData() == screen
    finally:
        reopened.close()


def test_alias_dialog_applies_and_persists_aliases(app, settings, tmp_path, monkeypatch):
    manager = HudManager(settings=settings, hud_directory=tmp_path / 'huds')
    server = manager._start_overlay_server()
    server.publish({'teams': [{'side': 2, 'players': [{'name': 'MatchNick'}]}]})

    def save(dialog):
        assert dialog.table.item(0, 0).text() == 'MatchNick'
        dialog.table.item(0, 1).setText('Эфир')
        dialog.accept()
        return dialog.result()

    monkeypatch.setattr(PlayerAliasesDialog, 'exec', save)
    try:
        manager.hud_library.edit_player_aliases()
        assert server._state('deadlock-default', False)['telemetry']['teams'][0]['players'][0]['displayName'] == 'Эфир'
        assert json.loads(settings.value('hudPlayerAliases')) == {'MatchNick': 'Эфир'}
    finally:
        manager.close()


@pytest.fixture
def observer_without_live_game(monkeypatch, tmp_path):
    monkeypatch.setenv('LOCALAPPDATA', str(tmp_path))
    monkeypatch.setattr(win32, 'WindowsApi', Mock(side_effect=RuntimeError('Тест без игры')))


def test_manager_passes_the_selected_mode_and_remembers_it(app, settings, monkeypatch):
    start = Mock()
    monkeypatch.setattr(steam, 'launch_deadlock', start)
    window = HudManager(settings)
    try:
        assert not window.selective_hud.isChecked()
        window.selective_hud.click()
        window.launch_button.click()
        start.assert_called_once_with(True, panorama_health=True, native_hud={'customMinimapBackdrop': False, 'ingameHudKey': 'key_pad_0'})  # The custom HUD renders structures from telemetry.
        assert 'Steam' in window.status.text()
    finally:
        window.close()

    reopened = HudManager(settings)
    try:
        assert reopened.selective_hud.isChecked()
    finally:
        reopened.close()


def test_ingame_hud_key_is_read_on_launch_only_in_graphics_mode(app, settings, tmp_path):
    settings.setValue('observerGraphicsEnabled', False)
    window = HudManager(settings, hud_directory=tmp_path / 'huds')
    try:
        assert 'ingameHudKey' not in window._full_launch_options()[1]['native_hud']
        panel = window.live_stats
        panel.graphics_enabled.setChecked(True)
        assert window._full_launch_options()[1]['native_hud']['ingameHudKey'] == 'key_pad_0'
        panel.graphics.set_binding('ingameHud', 'F9')
        assert window._full_launch_options()[1]['native_hud']['ingameHudKey'] == 'key_f9'
        panel._reset_hotkeys()
        assert window._full_launch_options()[1]['native_hud']['ingameHudKey'] == 'key_pad_0'
        window._json_only = True
        assert 'ingameHudKey' not in window._full_launch_options()[1]['native_hud']
    finally:
        window.close()


def test_manager_passes_battle_report_colors_to_panorama(app, settings, monkeypatch, tmp_path):
    from zipfile import ZipFile

    start = Mock()
    monkeypatch.setattr(steam, 'launch_deadlock', start)
    archive = tmp_path / 'battle-report.zip'
    with ZipFile(archive, 'w') as package:
        package.writestr('hud.json', json.dumps({
            'id': 'battle-report', 'name': 'Battle Report', 'game': 'deadlock', 'author': 'Test', 'version': '1',
        }))
        package.writestr('index.html', '<html></html>')
        package.writestr('panel.json', json.dumps({'fields': [
            {'key': name, 'label': name, 'type': 'color', 'default': '#ffffff'}
            for name in ('leftColor', 'rightColor')
        ]}))
    manager = HudManager(settings, hud_directory=tmp_path / 'huds')
    try:
        assert manager.hud_library.install_package(archive)
        manager.hud_packages.set_settings('battle-report', {'leftColor': '#da2222', 'rightColor': '#266baa'})
        manager.launch_button.click()
        start.assert_called_once_with(False, panorama_health=True, native_hud={
            'minimapBackground': True, 'elements': {}, 'customMinimapBackdrop': False,
            'ingameHudKey': 'key_pad_0',
            'minimapTeamColors': {'left': '#da2222', 'right': '#266baa'}, 'nativeMinimapColors': True,
        })
        assert manager.minimap_colors.currentData() == 'native'
        manager.minimap_colors.setCurrentIndex(manager.minimap_colors.findData('hud'))
        manager.launch_button.click()
        assert start.call_args.kwargs['native_hud']['minimapTeamColors'] == {'left': '#da2222', 'right': '#266baa'}
        assert not start.call_args.kwargs['native_hud'].get('nativeMinimapColors')
        assert settings.value('nativeHud/minimapColors') == 'hud'
    finally:
        manager.close()


def test_manager_remembers_the_minimap_number_mode(app, settings, monkeypatch):
    start = Mock()
    monkeypatch.setattr(steam, 'launch_deadlock', start)
    window = HudManager(settings)
    try:
        assert window.minimap_numbers.currentData() == 'off'
        window.minimap_numbers.setCurrentIndex(window.minimap_numbers.findData('replace'))
        window.minimap_for_observer.setChecked(False)
        window.launch_button.click()
        start.assert_called_once_with(False, panorama_health=True, minimap_numbers='replace', native_hud={'customMinimapBackdrop': False, 'ingameHudKey': 'key_pad_0'})
    finally:
        window.close()

    reopened = HudManager(settings)
    try:
        assert reopened.minimap_numbers.currentData() == 'replace'
    finally:
        reopened.close()


def test_manager_can_exclude_minimap_labels_from_broadcast(app, settings, monkeypatch):
    start = Mock()
    monkeypatch.setattr(steam, 'launch_deadlock', start)
    window = HudManager(settings)
    try:
        assert window.minimap_in_broadcast.isChecked()
        assert not window.minimap_in_broadcast.isEnabled()
        window.minimap_numbers.setCurrentIndex(window.minimap_numbers.findData('overlay'))
        assert window.minimap_in_broadcast.isEnabled()
        window.minimap_in_broadcast.setChecked(False)
        window.minimap_for_observer.setChecked(False)
        window.launch_button.click()
        start.assert_called_once_with(False, panorama_health=True, minimap_numbers='local', native_hud={'customMinimapBackdrop': False, 'ingameHudKey': 'key_pad_0'})
    finally:
        window.close()

    reopened = HudManager(settings)
    try:
        assert reopened.minimap_numbers.currentData() == 'overlay'
        assert not reopened.minimap_in_broadcast.isChecked()
        assert not reopened.minimap_for_observer.isChecked()
    finally:
        reopened.close()


def test_manager_hides_local_minimap_and_keeps_receiving_markers(app, settings, monkeypatch, tmp_path):
    game = WindowSnapshot(10, 42, Rect(0, 0, 1200, 900), 96, True, False, 'Deadlock')
    screen = SimpleNamespace(geometry=lambda: QRect(0, 0, 1200, 900), devicePixelRatio=lambda: 1)
    api = SimpleNamespace(foreground_snapshot=lambda: game, monitor=lambda _: (game.rect, 'monitor'),
                          overlay_is_excluded=lambda _: True, exclude_overlay=lambda _: True)
    monkeypatch.setattr(minimap_local, 'screen_for_monitor', lambda *args: screen)
    monkeypatch.setattr(minimap_local, 'WindowsApi', lambda: api)
    now = 1_700_000_000_000
    monkeypatch.setattr(time, 'time_ns', lambda: now * 1_000_000)
    log = tmp_path / 'console.log'
    log.touch()
    window = HudManager(settings)
    window._health_log = PanoramaHealthLog(log)

    def move_marker(x):
        packet = {'version': 1, 'at': now, 'markers': [['7', 1, x, 9000, 200, 300]]}
        with log.open('a', encoding='utf-8') as stream:
            stream.write('[DOA-MINIMAP-LOCAL] ' + json.dumps(packet) + '\n')
        window._poll_panorama_health()

    try:
        assert window.minimap_for_observer.isChecked()
        assert not window.minimap_for_observer.isEnabled()
        window.minimap_numbers.setCurrentIndex(window.minimap_numbers.findData('overlay'))
        window.minimap_in_broadcast.setChecked(False)
        assert window.minimap_for_observer.isEnabled()
        move_marker(8200)
        assert window._local_minimap.isVisible()

        window.minimap_for_observer.setChecked(False)
        assert not window._local_minimap.isVisible()
        move_marker(8600)
        assert not window._local_minimap.isVisible()

        window.minimap_for_observer.setChecked(True)
        assert window._local_minimap.isVisible()
        assert window._health_log.minimap_markers() == (MinimapMarker('7', 1, 8600, 9000, 200, 300),)
    finally:
        window.close()


def test_source_tv_input_is_in_statistics_with_observer_and_source_tv_disabled(app, settings):
    window = HudManager(settings)
    window.show()
    try:
        assert not window.observer_enabled.isChecked()
        assert not window.source_tv.stop_button.isEnabled()
        assert not window.source_tv.url.isVisible()
        window._sections.button(window._statistics_section).click()
        assert window.source_tv.url.isVisible()
        assert window.source_tv.connect_button.isVisible()
    finally:
        window.close()


def test_custom_hud_can_be_imported_and_stays_selected_after_reopening(app, settings, tmp_path):
    library = tmp_path / 'HUDs'
    window = HudManager(settings, hud_directory=library)
    try:
        package = tmp_path / 'template.zip'
        window.hud_packages.export_template(package)
        assert window.hud_library.install_package(package)
        assert window.hud_library.selector.currentData() == 'my-deadlock-hud'
        assert window.hud_packages.active()['id'] == 'my-deadlock-hud'
        assert window.hud_library.edit.isEnabled()
    finally:
        window.close()

    reopened = HudManager(settings, hud_directory=library)
    try:
        assert reopened.hud_library.selector.currentData() == 'my-deadlock-hud'
        assert reopened.hud_packages.active()['id'] == 'my-deadlock-hud'
    finally:
        reopened.close()


def test_imported_emd_paper_hud_has_a_library_thumbnail(app, settings, tmp_path):
    settings.setValue('showHudMonitor', False)
    window = HudManager(settings, hud_directory=tmp_path / 'HUDs')
    try:
        builder = Path(__file__).resolve().parents[1] / 'hud-presets' / 'emd-paper' / 'build.py'
        archive = tmp_path / 'emd-paper.zip'
        run_path(str(builder))['build'](archive)
        assert window.hud_library.install_package(archive)
        card = window.hud_library.cards.currentItem()
        assert card.data(Qt.ItemDataRole.UserRole) == 'battle-report-stock-8701'
        assert not card.icon().pixmap(218, 124).isNull()
        assert window.hud_packages.active()['id'] == 'battle-report-stock-8701'
    finally:
        window.close()


def test_hud_opacity_is_shared_and_persists(app, settings, tmp_path):
    library = tmp_path / 'HUDs'
    window = HudManager(settings, hud_directory=library)
    try:
        slider = window.hud_library.opacity
        assert (slider.minimum(), slider.maximum(), slider.value()) == (0, 100, 100)
        slider.setValue(45)
        assert window.hud_packages.active()['opacity'] == 45

        package = tmp_path / 'template.zip'
        window.hud_packages.export_template(package)
        assert window.hud_library.install_package(package)
        assert window.hud_packages.active()['opacity'] == 45
        assert window.hud_packages.active('deadlock-default')['opacity'] == 45
        window.hud_library.variants.setCurrentIndex(2)
        assert window.hud_library._package_route(preview=True) == '/hud/?package=my-deadlock-hud&variant=player&preview=1'
    finally:
        window.close()

    reopened = HudManager(settings, hud_directory=library)
    try:
        assert reopened.hud_library.opacity.value() == 45
        assert reopened.hud_packages.active()['opacity'] == 45
    finally:
        reopened.close()


def test_desktop_overlay_toggle_closes_window_and_remembers_preference(app, settings, monkeypatch, tmp_path):
    factory = Mock()
    server = Mock(url='http://127.0.0.1:53557')
    monkeypatch.setattr('observer_assist.hud_manager.DesktopHud', factory)
    monkeypatch.setattr('observer_assist.hud_manager.PanoramaTelemetryServer', Mock(return_value=server))
    window = HudManager(settings, hud_directory=tmp_path / 'HUDs')
    try:
        checkbox = window.hud_library.desktop_overlay
        assert not checkbox.isChecked()
        checkbox.setChecked(True)
        factory.assert_called_once_with(server.url, window, exclude_capture=False, monitor_id='',
                                        live_available=server.hud_live_available)
        factory.return_value.start.assert_called_once()
        checkbox.setChecked(False)
        factory.return_value.close.assert_called_once()
        assert not settings.value('desktopHudEnabled', type=bool)
        checkbox.setChecked(True)
    finally:
        window.close()
    assert factory.return_value.close.call_count == 2
    assert settings.value('desktopHudEnabled', type=bool)


def test_json_mode_suspends_overlay_without_changing_telemetry_or_overlay_preference(
    app, settings, monkeypatch, tmp_path,
):
    overlay = Mock()
    factory = Mock(return_value=overlay)
    monkeypatch.setattr('observer_assist.hud_manager.DesktopHud', factory)
    monkeypatch.setattr('observer_assist.hud_manager.PanoramaTelemetryServer', partial(PanoramaTelemetryServer, port=0))
    monkeypatch.setattr('observer_assist.live_stats_panel.StatsLanServer', partial(StatsLanServer, port=0))
    monkeypatch.setattr('observer_assist.live_stats_panel.lan_interfaces',
                        lambda: [('Loopback', IPv4Interface('127.0.0.1/8'))])
    settings.setValue('desktopHudEnabled', True)
    settings.setValue('panoramaEnabled', True)
    settings.setValue('statsExportEnabled', True)
    window = HudManager(settings, hud_directory=tmp_path / 'HUDs')
    try:
        bridge = window._start_overlay_server()
        # Both clipboard buttons must supply a URL understood by the
        # currently installed companion versions, without key input.
        from urllib.parse import parse_qs, urlsplit
        window.live_stats.copy_json.click()
        stat_url = QApplication.clipboard().text()
        assert stat_url == window.live_stats._export.url
        assert not urlsplit(stat_url).query
        window.live_stats.copy_pov_json.click()
        pov_url = QApplication.clipboard().text()
        assert pov_url == window.live_stats._export.pov_url
        assert not urlsplit(pov_url).query
        assert not settings.contains('statsExportToken')
        checkbox = window.hud_library.desktop_overlay
        assert checkbox.isChecked()
        window.json_mode.click()
        assert not checkbox.isEnabled()
        assert not checkbox.isChecked()
        overlay.close.assert_called_once()
        assert settings.value('desktopHudEnabled', type=bool)
        assert window.panorama_enabled.isChecked()
        assert window._start_overlay_server() is bridge
        assert window.live_stats._export.pov_url == pov_url
        assert window.sections.currentWidget().isAncestorOf(window.source_tv.connection)
        assert window.sections.currentWidget().isAncestorOf(window.live_stats.copy_pov_json)

        players = [{'name': f'Player {i}', 'portraitX': i * 10} for i in range(1, 13)]
        telemetry = {
            'gameClock': '10:00', 'selected': {'player': 'Player 2'},
            'teams': [{'side': 2, 'players': players[::2]}, {'side': 3, 'players': players[1::2]}],
        }
        window._health_log = Mock(match_id='12345678', broadcast_url=None)
        window._health_log.poll.return_value = ('Player 2', 150, 200)
        window._health_log.telemetry.return_value = telemetry
        worker = Mock(wraps=window._broadcast_kda.update)
        monkeypatch.setattr(window._broadcast_kda, 'update', worker)
        window._poll_panorama_health()
        worker.assert_called_once_with('12345678', {**telemetry, 'matchId':'12345678'})
        with urlopen(pov_url, timeout=2) as response:
            payload = json.load(response)
        assert list(payload['panorama_slots'].values()) == [player['name'] for player in players]
        assert payload['panorama_observed_slot'] == 2
        assert payload['panorama_match_id'] == '12345678'
        with urlopen(bridge.url + '/doa-objective-status', timeout=2) as response:
            status = json.load(response)
        assert status['reason'] == 'waiting-for-relay' and status['nativeSeconds'] == 600
        window.panorama_enabled.setChecked(False)
        assert bridge.telemetry is None
        window.panorama_enabled.setChecked(True)
    finally:
        window.close()

    factory.reset_mock()
    reopened = HudManager(settings, hud_directory=tmp_path / 'HUDs')
    try:
        assert reopened.json_mode.isChecked()
        factory.assert_not_called()
        reopened.hud_mode.click()
        assert reopened.hud_library.desktop_overlay.isChecked()
        factory.assert_called_once()
    finally:
        reopened.close()


def test_theme_and_statistics_navigation(app, settings, tmp_path):
    window = HudManager(settings, hud_directory=tmp_path / 'HUDs')
    try:
        assert [window._sections.button(i).text() for i in window._primary_sections] == ['HUD','Команды','Игроки','Матчи','Турниры','Данные','Настройки']
        assert window._sections.button(window._settings_section) is window._advanced_button
        assert window._quick_button.text()=='Быстрый старт'
        from observer_assist.observer_graphics import PANELS
        library = window.hud_library
        assert {library.broadcast_route.itemData(i) for i in range(library.broadcast_route.count())} == {'/hud/', *PANELS}
        library.broadcast_route.setCurrentIndex(library.broadcast_route.findData('/overview/'))
        from unittest.mock import patch
        with patch.object(window.live_stats, '_copy_live_preview') as copy:
            library._copy_broadcast()
            copy.assert_called_once_with('/overview/')
        panel=window.tournaments
        assert panel.layout().indexOf(panel.winner.parentWidget()) < panel.layout().indexOf(panel.team.parentWidget())
        assert not window.sections.currentWidget().isAncestorOf(window.source_tv.connection)
        assert window.dark_theme.isChecked()
        assert all(not button.text() and not button.icon().isNull() and button.accessibleName()
                   for button in (window.light_theme, window.dark_theme))
        window.light_theme.click()
        assert window.light_theme.isChecked()
        assert '#f8fafb' in window.styleSheet()
    finally:
        window.close()

    reopened = HudManager(settings, hud_directory=tmp_path / 'HUDs')
    try:
        assert reopened.light_theme.isChecked()
    finally:
        reopened.close()


def test_saved_statistics_initialize_the_hud_server_with_the_series(app, settings, monkeypatch, tmp_path):
    server = Mock()
    factory = Mock(return_value=server)
    monkeypatch.setattr('observer_assist.hud_manager.PanoramaTelemetryServer', factory)
    settings.setValue('heroHistoryEnabled', True)
    settings.setValue('seriesBestOf', 3)
    settings.setValue('seriesLeftWins', 1)

    window = HudManager(settings, hud_directory=tmp_path / 'HUDs')
    try:
        factory.assert_called_once()
        assert factory.call_args.kwargs['packages'] is window.hud_packages
        assert factory.call_args.kwargs['match_backup'] is window._match_backup
        assert factory.call_args.kwargs['tournament_provider']() == []
        server.set_series.assert_called_once_with(3, 1, 0)
        server.set_hero_history_enabled.assert_called_once_with(True)
    finally:
        window.close()


def test_observer_module_closes_and_reopens_without_leaving_active_state(app, settings, observer_without_live_game):
    window = HudManager(settings)
    window.show()
    try:
        assert window.observer_panel is None
        window.observer_enabled.click()
        panel = window.observer_panel
        assert panel.isVisible()
        assert not panel.state.analysis_enabled
        panel.state.toggle_analysis()

        window.observer_enabled.click()
        assert not panel.state.analysis_enabled
        assert not panel.timer.isActive()
        assert not panel.overlay.isVisible()
        assert window.observer_panel is None

        window.observer_enabled.click()
        reopened = window.observer_panel
        assert reopened is not panel
        reopened.close()
        assert not window.observer_enabled.isChecked()
        assert window.observer_panel is None
    finally:
        window.close()


def test_closing_manager_cancels_pending_observer_capture(app, settings, observer_without_live_game):
    window = HudManager(settings)
    window.show()
    window.observer_enabled.click()
    panel = window.observer_panel
    snapshot = Mock()
    panel.api = SimpleNamespace(snapshot=snapshot)
    game = WindowSnapshot(10, os.getpid() + 1, Rect(0, 0, 1920, 1080), 96, True, False, 'Deadlock')
    panel.windows_combo.clear()
    panel.windows_combo.addItem('Deadlock', game)
    panel.capture_window()
    assert not panel.isVisible()
    assert not window.isVisible()

    window.close()
    QTest.qWait(450)

    snapshot.assert_not_called()
    assert window.observer_panel is None


def test_observer_capture_restores_manager_when_capture_fails(app, settings, observer_without_live_game):
    window = HudManager(settings)
    window.show()
    try:
        window.observer_enabled.click()
        panel = window.observer_panel
        panel.api = SimpleNamespace(snapshot=Mock(return_value=None))
        game = WindowSnapshot(10, os.getpid() + 1, Rect(0, 0, 1920, 1080), 96, True, False, 'Deadlock')
        panel.windows_combo.clear()
        panel.windows_combo.addItem('Deadlock', game)
        panel.capture_window()
        assert not window.isVisible()

        QTest.qWait(450)

        assert window.isVisible()
        assert panel.isVisible()
        assert 'Снимок не получен' in panel.status.text()
    finally:
        window.close()


def test_slave_tournament_and_series_are_read_only_and_local_state_returns(app, settings, tmp_path):
    from observer_assist.tournaments import TournamentStore
    window = HudManager(settings, hud_directory=tmp_path / 'HUDs')
    try:
        local = window.tournament_store.create('Local Cup')
        settings.setValue('tournament/active', local)
        window.tournaments._refresh_local()
        window.series_best_of.setCurrentIndex(window.series_best_of.findData(3))
        window.series_left_wins.setValue(1)
        assert window._shared_hud_state()['series'] == [3, 1, 0]
        with TournamentStore(tmp_path / 'main.sqlite3') as main:
            remote = main.create('Main Cup')
            left = main.add_team(remote, 'Alpha')
            right = main.add_team(remote, 'Beta')
            snapshot = {'tournament': main.get(remote), 'amber': left, 'sapphire': right, 'series': [5, 2, 1]}
        window._sync_role_changed('slave')
        assert not window.tournaments.create.isEnabled()
        assert not window.series_best_of.isEnabled()
        window._apply_shared_hud_state(snapshot)
        assert window.tournaments.history.name == 'Main Cup'
        assert window.tournaments.history.team_name(2) == 'Alpha'
        assert window._series == (5, 2, 1)
        assert settings.value('seriesBestOf', type=int) == 3
        assert window.tournament_store.list() == [(local, 'Local Cup')]
        window._sync_role_changed('standalone')
        assert window.tournaments.history.name == 'Local Cup'
        assert window._series == (3, 1, 0)
        assert window.tournaments.create.isEnabled()
        assert window.series_best_of.isEnabled()
    finally:
        window.close()


def test_battle_report_center_vitals_is_a_persistent_per_package_layout(app, settings, tmp_path):
    from runpy import run_path
    from pathlib import Path

    library = tmp_path / 'HUDs'
    pack = run_path(str(Path(__file__).resolve().parents[1] / 'hud-presets/pack.py'))['pack']
    archive = tmp_path / 'battle-report.zip'
    pack('battle-report', archive)
    window = HudManager(settings, hud_directory=library)
    try:
        picker = window.hud_library
        assert picker.install_package(archive)
        assert picker.variants.currentData() == ''
        index = picker.variants.findData('center-vitals')
        assert index > 0
        assert 'над способностями' in picker.variants.itemText(index)
        picker.variants.setCurrentIndex(index)
        assert window.hud_packages.active()['variant'] == 'center-vitals'
        picker.selector.setCurrentIndex(picker.selector.findData('deadlock-default'))
        assert not window.hud_packages.active().get('variant')
        assert window.hud_packages.active('battle-report')['variant'] == 'center-vitals'
    finally:
        window.close()

    reopened = HudManager(settings, hud_directory=library)
    try:
        picker = reopened.hud_library
        picker.selector.setCurrentIndex(picker.selector.findData('battle-report'))
        assert picker.variants.currentData() == 'center-vitals'
        assert picker._package_route() == '/hud/?package=battle-report&variant=center-vitals'
        picker.variants.setCurrentIndex(0)
        assert not reopened.hud_packages.active().get('variant')
    finally:
        reopened.close()


def test_explicit_hud_minimap_uses_builtin_defaults_even_after_reopening(app, settings, monkeypatch, tmp_path):
    start = Mock()
    monkeypatch.setattr(steam, 'launch_deadlock', start)
    for reopen in (False, True):
        manager = HudManager(settings, hud_directory=tmp_path / 'huds')
        try:
            if reopen:
                assert manager.minimap_colors.currentData() == 'hud'
            else:
                manager.minimap_colors.setCurrentIndex(manager.minimap_colors.findData('hud'))
            manager.launch_button.click()
            palette = manager.hud_packages.settings(manager.hud_packages.active()['id'])
            native = start.call_args.kwargs.get('native_hud', {})
            assert native.get('minimapTeamColors') == {'left': palette['leftColor'], 'right': palette['rightColor']}
            assert not native.get('nativeMinimapColors')
        finally:
            manager.close()


def test_manager_launch_uses_configured_palette_of_builtin_hud(app, settings, monkeypatch, tmp_path):
    start = Mock()
    monkeypatch.setattr(steam, 'launch_deadlock', start)
    window = HudManager(settings, hud_directory=tmp_path / 'huds')
    try:
        active = window.hud_packages.active()['id']
        values = window.hud_packages.settings(active)
        window.hud_packages.set_settings(active, {**values, 'leftColor': '#10d9e0', 'rightColor': '#d9d235'})
        window.launch_button.click()
        assert start.call_args.kwargs['native_hud']['minimapTeamColors'] == {
            'left': '#10d9e0', 'right': '#d9d235'}
    finally:
        window.close()


def test_gold_active_hud_caption_and_series_step_buttons(app, settings, tmp_path):
    window = HudManager(settings, hud_directory=tmp_path / 'HUDs')
    try:
        active = window.hud_packages.get(window.hud_library.selector.currentData())
        assert window.hud_library.package_identity.text() == f'{active.name} · {active.version}'
        window.series_best_of.setCurrentIndex(window.series_best_of.findData(3))
        field = window.series_left_wins.parentWidget()
        plus = field.findChild(__import__('PySide6.QtWidgets', fromlist=['QPushButton']).QPushButton, 'seriesPlus')
        minus = field.findChild(__import__('PySide6.QtWidgets', fromlist=['QPushButton']).QPushButton, 'seriesMinus')
        assert plus.text() == '+' and minus.text() == '−'
        plus.click()
        assert window.series_left_wins.value() == 1
        minus.click()
        assert window.series_left_wins.value() == 0
        window._sync_role_changed('slave')
        assert not plus.isEnabled()
    finally:
        window.close()


@pytest.mark.parametrize('enabled, variant, timer, notice, expected', [
    (True, '', True, False, True),
    (False, '', True, False, False),
    (True, 'player', True, False, False),
    (True, '', False, False, False),
])
def test_native_rift_suppression_follows_active_desktop_hud(
        app, settings, monkeypatch, tmp_path, enabled, variant, timer, notice, expected):
    from PySide6.QtCore import QSignalBlocker

    launch = Mock()
    monkeypatch.setattr(steam, 'launch_deadlock', launch)
    window = HudManager(settings, hud_directory=tmp_path / 'huds')
    try:
        key = 'deadlock-default'
        window.hud_packages.set_variant(key, variant)
        window.hud_packages.set_settings(key, {
            **window.hud_packages.settings(key), 'showRiftTimer': timer,
        })
        with QSignalBlocker(window.hud_library.desktop_overlay):
            window.hud_library.desktop_overlay.setChecked(enabled)
        window.launch_button.click()
        assert launch.call_args.kwargs.get('native_hud', {}).get('suppressRiftAnnouncement', False) is expected
    finally:
        window.close()


def test_stock_battle_report_rift_notice_respects_objectives_and_variant(app, settings, monkeypatch, tmp_path):
    from PySide6.QtCore import QSignalBlocker

    launch = Mock()
    monkeypatch.setattr(steam, 'launch_deadlock', launch)
    window = HudManager(settings, hud_directory=tmp_path / 'huds')
    try:
        package = window.hud_packages.install_stock_battle_report()
        window.hud_packages.activate(package.id)
        values = window.hud_packages.settings(package.id)
        with QSignalBlocker(window.hud_library.desktop_overlay):
            window.hud_library.desktop_overlay.setChecked(True)
        for variant, objectives, timer, notice, expected in [
            ('center-vitals', True, False, True, True),
            ('scoreboard', True, True, False, True),
            ('minimap', True, True, True, False),
            ('', False, True, True, False),
            ('', True, False, False, False),
        ]:
            window.hud_packages.set_variant(package.id, variant)
            window.hud_packages.set_settings(package.id, {
                **values, 'showObjectives': objectives, 'showRiftTimer': timer, 'showRiftNotice': notice,
            })
            window.launch_button.click()
            assert launch.call_args.kwargs.get('native_hud', {}).get('suppressRiftAnnouncement', False) is expected
    finally:
        window.close()


def test_primary_observer_director_enables_panorama_without_legacy_image_calibration(app, settings, monkeypatch):
    from observer_assist import hud_manager
    monkeypatch.setattr(hud_manager,'create_panel',lambda:pytest.fail('legacy image recognizer opened'))
    window=HudManager(settings)
    try:
        window.panorama_enabled.setChecked(False)
        assert not window.panorama_enabled.isChecked()
        window.director.enabled.setChecked(True)
        assert window.panorama_enabled.isChecked()
        assert window.observer_panel is None and not window.observer_enabled.isChecked()
        window.panorama_enabled.setChecked(False)
        assert not window.director.enabled.isChecked()
    finally:
        window.close()


def test_swap_minimap_palette_changes_colors_only(app, settings, tmp_path):
    manager=HudManager(settings,hud_directory=tmp_path/'huds')
    try:
        ident=manager.hud_packages.active()['id']
        before=manager.hud_packages.settings(ident)
        manager.swap_hud_team_colors()
        after=manager.hud_packages.settings(ident)
        assert after=={**before,'leftColor':before['rightColor'],'rightColor':before['leftColor']}
        assert settings.value(f'customHud/{ident}/leftColor')==after['leftColor']
        assert manager.hud_packages.active()['id']==ident
    finally:
        manager.close()


def test_operator_workspace_has_quick_links_and_collapsible_settings(app, settings, tmp_path):
    from PySide6.QtWidgets import QApplication, QWidget
    window=HudManager(settings,hud_directory=tmp_path/'HUDs')
    try:
        tid=window.tournament_store.create('Cup')
        left=window.tournament_store.add_team(tid,'Team Alpha')
        right=window.tournament_store.add_team(tid,'Team Beta')
        window.tournaments._refresh_local()
        window.tournaments.tournament.setCurrentIndex(window.tournaments.tournament.findData(tid))
        window.tournaments.amber.setCurrentIndex(window.tournaments.amber.findData(left))
        window.tournaments.sapphire.setCurrentIndex(window.tournaments.sapphire.findData(right))
        assert window.tournaments.history.name == 'Cup'
        assert window.tournaments.history.team_name(2) == 'Team Alpha'
        assert window.tournaments.history.team_name(3) == 'Team Beta'
        window._observed_match_id='148639075'
        window.copy_match_id.setEnabled(True)
        window.copy_match_id.click()
        assert QApplication.clipboard().text()=='148639075'
        window.show()
        window._open_section(window._matches_section)
        window.calendar_tabs.setCurrentIndex(1)
        assert window.sections.currentIndex()==window._matches_section
        assert not window.tournaments.clear_results.isVisible()
        window.tournaments.history_toggle.click()
        assert window.tournaments.clear_results.isVisible()
        window._open_section(window._hud_section)
        assert window.hud_library.create_hud.isVisible()
        assert not window.hud_library.edit_layout.isVisible()
        window.hud_library.advanced_toggle.click()
        assert window.hud_library.edit_layout.isVisible()
        assert window.hud_library.import_button.isVisible()
        window._open_section(window._settings_section)
        assert window.sections.currentWidget().isAncestorOf(window.live_stats.graphics_panel)
        assert not window.live_stats.hotkey_change_buttons[0].isVisible()
        window.live_stats.graphics_advanced_toggle.click()
        assert window.live_stats.hotkey_change_buttons[0].isVisible()
        window._open_section(window._statistics_section)
        assert window.sections.currentWidget().isAncestorOf(window.live_stats.copy_json)
        assert window.sections.currentWidget().isAncestorOf(window.current_match_id)
        assert not window.tournaments.dsm_lan_connect.isVisible()
        assert not window.legacy_series_controls.isVisible()
        window._open_section(window._hud_section)
        assert not window.minimap_appearance.isVisible() and not window.selective_hud.isVisible()
        assert not hasattr(window.hud_library,'nickname_scale_button')
        assert callable(window.hud_library.nickname_scale_action)
        window._open_section(window._sync_section)
        assert window.sections.currentWidget().isAncestorOf(window.hud_sync)
        window.resize(710,590);app.processEvents()
        assert all(window._rail.rect().contains(b.geometry()) for b in [*(window._sections.button(i) for i in window._primary_sections), window._advanced_button])
    finally:
        window.close()


def test_data_workspace_has_only_match_source_and_two_lan_links(app, settings, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QCheckBox, QComboBox, QGroupBox, QLineEdit, QPushButton, QToolButton
    settings.setValue('showHudMonitor', False)
    monkeypatch.setattr('observer_assist.live_stats_panel.lan_interfaces',
                        lambda: [('Test interface', IPv4Interface('127.0.0.1/8'))])
    stat_url = 'http://127.0.0.1:53558/api/v1/stats'
    pov_url = 'http://127.0.0.1:53558/api/v1/pov/match'
    settings.setValue('statsExportToken','test')
    export = Mock(url=stat_url, pov_url=pov_url, address='127.0.0.1', port=53558)
    monkeypatch.setattr('observer_assist.live_stats_panel.StatsLanServer', Mock(return_value=export))
    window = HudManager(settings, hud_directory=tmp_path/'HUDs')
    try:
        window.show()
        window._open_section(window._statistics_section)
        panel = window.live_stats
        panel.start_automatic_lan()
        expected = {window.copy_match_id, window.panorama_enabled, window.source_tv.url,
                    window.source_tv.connect_button, window.source_tv.stop_button,
                    panel.share, panel.network, panel.copy_json, panel.copy_pov_json}
        for size in ((710, 590), (1440, 900), (2048, 1080)):
            window.resize(*size)
            app.processEvents()
            page = window.sections.currentWidget()
            visible = {widget for typ in (QCheckBox, QComboBox, QLineEdit, QPushButton, QToolButton)
                       for widget in page.findChildren(typ) if widget.isVisibleTo(page)}
            assert visible == expected, [(type(w).__name__, w.objectName(), w.text() if hasattr(w,'text') else '') for w in visible.symmetric_difference(expected)]
            assert {g.title() for g in page.findChildren(QGroupBox) if g.isVisibleTo(page)} == {'Данные матча', 'Статистика матча'}
            assert not window._legacy_match_panel.isVisible()
            assert not panel.hero_history.isVisible()
        assert panel.copy_json.text() == 'Копировать URL для Stat Manager'
        panel.copy_json.click()
        assert QApplication.clipboard().text() == stat_url
        panel.copy_pov_json.click()
        assert QApplication.clipboard().text() == pov_url
        panel.share.setChecked(False)
        assert not panel.copy_json.isEnabled() and not panel.copy_pov_json.isEnabled()
        export.close.assert_called_once()
    finally:
        window.close()


def test_series_follows_team_ids_when_sides_swap(app, settings, tmp_path):
    window=HudManager(settings,hud_directory=tmp_path/'HUDs')
    try:
        tid=window.tournament_store.create('Cup')
        left=window.tournament_store.add_team(tid,'Alpha')
        right=window.tournament_store.add_team(tid,'Beta')
        third=window.tournament_store.add_team(tid,'Gamma')
        panel=window.tournaments
        panel._refresh_local()
        panel.tournament.setCurrentIndex(panel.tournament.findData(tid))
        panel.amber.setCurrentIndex(panel.amber.findData(left))
        panel.sapphire.setCurrentIndex(panel.sapphire.findData(right))
        window.series_best_of.setCurrentIndex(window.series_best_of.findData(3))
        window.series_left_wins.setValue(2)
        window.series_right_wins.setValue(1)
        panel.swap_sides_button.click()
        assert (panel.history.left,panel.history.right)==(right,left)
        assert window._series==(3,1,2)
        panel.swap_sides_button.click()
        assert window._series==(3,2,1)
        panel.sapphire.setCurrentIndex(panel.sapphire.findData(third))
        assert window._series==(3,0,0)
    finally:
        window.close()


def test_database_folder_moves_both_hud_databases_on_restart(app, settings, tmp_path):
    old=tmp_path/'original'
    hud=old/'HUDs'
    window=HudManager(settings,hud_directory=hud)
    tournament=window.tournament_store.create('Cup Storage')
    window._ensure_match_backup()
    target=tmp_path/'new database'
    window.database_storage.request(target)
    assert window.database_directory==old.resolve()
    window.close()
    window=HudManager(settings,hud_directory=hud)
    try:
        assert window.database_directory==target.resolve()
        assert window.tournament_store.get(tournament)['name']=='Cup Storage'
        assert window._match_backup_path==target/'history.sqlite3'
        assert (target/'history.sqlite3').exists()
        assert (old/'tournaments.sqlite3').exists()
    finally:
        window.close()


@pytest.mark.parametrize('running', [(False, False), (True, False, False)])
def test_game_exit_and_launch_timeout_remove_session_pack(monkeypatch, tmp_path, running):
    monkeypatch.setenv('LOCALAPPDATA', str(tmp_path))
    normal = tmp_path / 'normal.vpk'
    normal.write_bytes(b'normal')
    installed = tmp_path / 'pak88_dir.vpk'
    installed.write_bytes(b'normal')
    monkeypatch.setattr(panorama_mount, 'packs', lambda: (normal, tmp_path/'minimap.vpk'))
    monkeypatch.setattr(steam, 'is_deadlock_running', Mock(side_effect=running))
    clock = iter((0, 0, 91))
    monkeypatch.setattr(panorama_mount, 'time', SimpleNamespace(monotonic=lambda: next(clock), sleep=lambda _: None))
    panorama_mount.watch(installed, normal.name + '|' + panorama_mount._file_id(installed))
    assert not installed.exists()


def test_old_watcher_keeps_new_session_with_same_package(monkeypatch, tmp_path):
    monkeypatch.setenv('LOCALAPPDATA', str(tmp_path))
    normal = tmp_path/'normal.vpk'
    normal.write_bytes(b'normal')
    installed = tmp_path/'pak88_dir.vpk'
    installed.write_bytes(b'normal')
    monkeypatch.setattr(panorama_mount, 'packs', lambda: (normal, tmp_path/'minimap.vpk'))
    old = normal.name + '|' + panorama_mount._file_id(installed)
    panorama_mount._replace(installed, normal)
    panorama_mount.restore(installed, old)
    assert installed.read_bytes() == b'normal'


def test_opening_manager_and_switching_modes_never_mounts_panorama(app, settings, monkeypatch, tmp_path):
    mount = Mock()
    monkeypatch.setattr(panorama_mount, 'mount', mount)
    window = HudManager(settings, hud_directory=tmp_path/'huds')
    try:
        window.json_mode.click()
        window.panorama_enabled.setChecked(True)
        window.hud_mode.click()
        mount.assert_not_called()
    finally:
        window.close()


def test_broadcast_desk_layout_at_operator_sizes(app, settings, tmp_path):
    settings.setValue('showHudMonitor',False)
    window=HudManager(settings,hud_directory=tmp_path/'HUDs')
    try:
        window.show()
        for size in ((710,590),(1180,760),(1440,900)):
            window.resize(*size)
            app.processEvents()
            for index in window._primary_sections:
                window._open_section(index)
                app.processEvents()
                page=window.sections.currentWidget()
                assert page.horizontalScrollBar().maximum()==0, (index,size,page.horizontalScrollBar().maximum(),
                    sorted([(w.minimumSizeHint().width(),type(w).__name__,w.objectName(),
                             w.text() if hasattr(w,'text') else w.title() if hasattr(w,'title') else '')
                            for w in page.widget().findChildren(QWidget) if w.isVisibleTo(page.widget())],reverse=True)[:8])
                assert page.widget().width()>=page.viewport().width()-2
            assert all(window._rail.rect().contains(b.geometry()) for b in [window._quick_button,*(window._sections.button(i) for i in window._primary_sections)])
    finally:
        window.close()


@pytest.mark.parametrize('profile', [None, 'citadel/addons/profile_default'])
def test_managed_pack_is_in_an_active_search_path_before_base_and_profile(tmp_path, monkeypatch, profile):
    import re
    citadel = tmp_path / 'game' / 'citadel'
    citadel.mkdir(parents=True)
    pack = tmp_path / 'normal.vpk'
    pack.write_bytes(b'full telemetry')
    configuration = citadel / 'gameinfo.gi'
    profile_block = (f'      // Deadlock Mod Manager - Start\r\n      Game "{profile}"\r\n'
                     '      Mod citadel\r\n      Write citadel\r\n      // Deadlock Mod Manager - End\r\n') if profile else ''
    original = ('"GameInfo"\r\n{\r\n  // SearchPaths {}\r\n  FileSystem\r\n  {\r\n'
                '    "SearchPaths" // game mounts\r\n    {\r\n      Game_Language citadel_*LANGUAGE*\r\n'
                '      Game_LowViolence citadel_lv [$WIN32]\r\n'
                + profile_block + '      Game citadel\r\n      Game core\r\n    }\r\n  }\r\n}\r\n').encode()
    configuration.write_bytes(original)
    if profile:
        other = citadel.parent / profile / 'pak01_dir.vpk'
        other.parent.mkdir(parents=True)
        other.write_bytes(b'standalone mod owned by the operator')
    monkeypatch.setenv('LOCALAPPDATA', str(tmp_path))
    monkeypatch.setattr(panorama_mount, 'packs', lambda: (pack, tmp_path / 'minimap.vpk'))
    monkeypatch.setattr(panorama_mount.subprocess, 'Popen', Mock())
    monkeypatch.setattr(panorama_mount.subprocess, 'DETACHED_PROCESS', 8, raising=False)

    installed = panorama_mount.mount(citadel, minimap_only=False)
    try:
        # Source 2 resolves the first Game directory providing the resource.
        roots = re.findall(r'(?im)^\s*Game\s+"?([^\s"]+)', configuration.read_text())
        first = citadel.parent / roots[0]
        mounted_config = configuration.read_bytes()
        assert mounted_config.index(b'[$WIN32]') < mounted_config.index(b'// Deadlock HUD Manager - session start')
        if profile:
            assert mounted_config.index(b'// Deadlock HUD Manager - session end') < mounted_config.index(b'// Deadlock Mod Manager - Start')
        assert installed.parent == first
        assert first != (citadel.parent / profile if profile else citadel)
        assert installed.read_bytes() == b'full telemetry'
        assert (b'Write' in configuration.read_bytes() and b'Mod' in configuration.read_bytes())
        configuration.write_bytes(configuration.read_bytes() + b'// external edit\r\n')
    finally:
        panorama_mount.restore(installed)
    assert configuration.read_bytes() == original + b'// external edit\r\n'
    assert not installed.exists()
    if profile:
        assert other.read_bytes() == b'standalone mod owned by the operator'


def test_failed_watcher_start_restores_private_search_path_and_pack(monkeypatch, tmp_path):
    game = tmp_path / 'citadel'
    game.mkdir()
    config = game / 'gameinfo.gi'
    stock = b'GameInfo { FileSystem { SearchPaths { Game citadel Game core } } }'
    config.write_bytes(stock)
    pack = tmp_path / 'normal.vpk'
    pack.write_bytes(b'pack')
    monkeypatch.setenv('LOCALAPPDATA', str(tmp_path))
    monkeypatch.setattr(panorama_mount, 'packs', lambda: (pack, tmp_path / 'minimap.vpk'))
    monkeypatch.setattr(panorama_mount.subprocess, 'DETACHED_PROCESS', 8, raising=False)
    monkeypatch.setattr(panorama_mount.subprocess, 'Popen', Mock(side_effect=OSError('watcher unavailable')))
    with pytest.raises(OSError, match='watcher unavailable'):
        panorama_mount.mount(game, minimap_only=False)
    assert config.read_bytes() == stock
    assert not list(game.rglob('*.vpk'))


def test_reader_attaches_when_steam_library_appears_after_hud_start(app, settings, monkeypatch, tmp_path):
    import observer_assist.hud_manager as manager_module
    from types import SimpleNamespace
    available = False
    def locate():
        if not available:
            raise RuntimeError('Steam library is not mounted')
        return tmp_path
    monkeypatch.setattr(manager_module, 'sys', SimpleNamespace(platform='win32'))
    monkeypatch.setattr(steam, 'find_deadlock_citadel', locate)
    monkeypatch.setattr(manager_module, 'PanoramaTelemetryServer', partial(PanoramaTelemetryServer, port=0))
    settings.setValue('panoramaEnabled', True)
    window = HudManager(settings, hud_directory=tmp_path / 'HUDs')
    try:
        assert window._health_timer.isActive()
        available = True
        (tmp_path / 'console.log').touch()
        window._health_timer.timeout.emit()
        with (tmp_path / 'console.log').open('a') as log:
            log.write('[DOA-MATCH-ID] 151906704\n')
        window._health_timer.timeout.emit()
        assert window._observed_match_id == '151906704'
    finally:
        window.close()


def test_data_only_launch_uses_telemetry_pack_and_stock_minimap(app, settings, monkeypatch, tmp_path):
    import observer_assist.hud_manager as manager_module
    from observer_assist.build_panorama_health import read_resource, read_vpk, OVERLAY_LAYOUT
    from tools.build_standalone_stats_mod import build
    game = tmp_path / 'game' / 'citadel'
    game.mkdir(parents=True)
    (game / 'gameinfo.gi').write_bytes(b'GameInfo { FileSystem { SearchPaths { Game citadel Game core } } }')
    bundled = tmp_path / 'ModManager' / 'HUD-Player-Positions-and-Stats-r15.vpk'
    build(bundled)
    monkeypatch.setattr(panorama_mount, 'standalone_pack', lambda: bundled, raising=False)
    monkeypatch.setattr(steam, 'sys', SimpleNamespace(platform='win32'))
    monkeypatch.setenv('LOCALAPPDATA', str(tmp_path))
    monkeypatch.setattr(steam, 'find_deadlock_citadel', lambda: game)
    monkeypatch.setattr(steam, 'find_steam', lambda: tmp_path / 'steam.exe')
    monkeypatch.setattr(steam, 'is_deadlock_running', lambda: False)
    start = Mock()
    monkeypatch.setattr(steam.subprocess, 'Popen', start)
    monkeypatch.setattr(steam.subprocess, 'DETACHED_PROCESS', 8, raising=False)
    settings.setValue('panoramaEnabled', True)
    settings.setValue('selectiveHud', True)
    window = HudManager(settings, hud_directory=tmp_path / 'HUDs')
    warnings = []
    monkeypatch.setattr(window, '_launch_warning', warnings.append)
    try:
        window.json_mode.click()
        window.custom_minimap_backdrop.setChecked(True)
        window.launch_button.click()
        assert not warnings
        assert '-condebug' in start.call_args.args[0]
        installed, = game.rglob('*.vpk')
        assert installed.name != 'pak88_dir.vpk'
        assert installed.read_bytes() == bundled.read_bytes()
        files = read_vpk(installed, None)
        assert not any('minimap' in name for name in files)
        assert b'opacity:' not in read_resource(files[OVERLAY_LAYOUT])[1][b'DATA']
        panorama_mount.restore(installed)
        assert not list(game.rglob('*.vpk'))
    finally:
        window.close()


@pytest.mark.parametrize('saved_mode', ['json', 'hud'])
def test_restarting_either_work_mode_resumes_the_panorama_reader(app, settings, tmp_path, saved_mode):
    settings.setValue('hudWorkMode', saved_mode)
    settings.setValue('panoramaEnabled', False)
    window = HudManager(settings, hud_directory=tmp_path/'HUDs')
    try:
        assert window.panorama_enabled.isChecked()
    finally:
        window.close()


def test_json_mode_suspends_all_local_graphics_and_reuses_preferences(app, settings, monkeypatch, tmp_path):
    settings.setValue('panoramaEnabled', False)
    settings.setValue('observerGraphicsEnabled', True)
    window = HudManager(settings, hud_directory=tmp_path / 'HUDs')
    try:
        window.json_mode.click()
        app.processEvents()
        assert window.panorama_enabled.isChecked()
        assert not window.live_stats.graphics_panel.isEnabled()
        assert not window.live_stats.graphics_enabled.isChecked()
        assert settings.value('observerGraphicsEnabled', type=bool)
        window.hud_mode.click()
        assert window.live_stats.graphics_panel.isEnabled()
        app.processEvents()
        assert window.live_stats.graphics_enabled.isChecked()
    finally:
        window.close()


def test_manual_sourcetv_statistics_reach_lan_without_fabricating_pov_and_native_wins(app,settings,tmp_path,monkeypatch):
    from stat_manager.hud_feed import HudReader
    from stat_manager.stat_manager import get_json, panorama_endpoints
    monkeypatch.setattr(HudManager,'_start_panorama_log',lambda *_:None)
    monkeypatch.setattr('observer_assist.live_stats_panel.StatsLanServer',partial(StatsLanServer,port=0))
    monkeypatch.setattr('observer_assist.live_stats_panel.lan_interfaces',
                        lambda:[('Loopback',IPv4Interface('127.0.0.1/8'))])
    settings.setValue('statsExportEnabled',True)
    settings.setValue('showHudMonitor',False)
    settings.setValue('observerGraphicsEnabled',False)
    window=HudManager(settings,hud_directory=tmp_path/'HUDs')
    try:
        mid='152367900'
        source=window.source_tv
        source._source=source._match_id=mid
        rows=[{'team':side,'name':f'Player {side}-{i}','heroId':79,'objectiveDamage':i*500,
               'heroDamage':7000+i,'heroHealing':300,'netWorth':9000,'kills':1,'deaths':0,'assists':2}
               for side in (2,3) for i in range(6)]
        source.consume({'type':'snapshot','matchId':mid,'gameSeconds':946,'players':rows})
        server=window._telemetry
        assert server is not None and server._hud_telemetry is None
        lan=window.live_stats._export
        try:
            window.live_stats.copy_json.click()
            stat_url=QApplication.clipboard().text()
            window.live_stats.copy_pov_json.click()
            pov_url=QApplication.clipboard().text()
            assert stat_url==lan.url and pov_url==lan.pov_url
            frame=HudReader().read('hud',get_json(panorama_endpoints(stat_url)['hud']))
            assert frame['matchId']==mid and frame['gameClock']=='15:46'
            assert len([p for t in frame['teams'] for p in t['players']])==12
            assert [p['objectiveDamage'] for p in frame['teams'][0]['players']]==[0,500,1000,1500,2000,2500]
            assert frame['kdaSource']=='sourcetv' and window._observed_match_id==mid
            assert get_json(pov_url)['status']!='live'
            log=Mock(match_id=None,broadcast_url=None)
            log.poll.return_value=None;log.telemetry.return_value=None;log.pov_telemetry.return_value=None
            log.minimap_state.return_value=None;log.drain_final_matches.return_value=[]
            log.minimap_markers.return_value=();log.pov_diagnostic.return_value={}
            window._health_log=log
            window._poll_panorama_health()
            assert server.stats()['matchId']==mid
            native={'matchId':'152367901','gameClock':'01:30','teams':[{'side':2,'players':[{'name':'Native','objectiveDamage':42}]}],
                    'nativeMatchLive':True,'matchEnded':False}
            log.match_id='152367901';log.telemetry.return_value=native
            window._poll_panorama_health()
            assert server.stats()['matchId']=='152367901'
            source.consume({'type':'snapshot','matchId':mid,'gameSeconds':947,'players':rows})
            assert server.stats()['matchId']=='152367901'
            log.match_id=None;log.telemetry.return_value=None
            window._poll_panorama_health()
            assert server.stats()['matchId']==mid
            source.stop()
            assert server.stats()['status']=='waiting'
        finally:window.live_stats.stop()
    finally:window.close()


def test_open_hud_overlay_creates_only_one_independent_window(app,settings,tmp_path,monkeypatch):
    from PySide6.QtCore import QObject, Signal
    layer=Mock()
    factory=Mock(return_value=layer)
    monkeypatch.setattr('observer_assist.hud_manager.DesktopHud',factory)
    captures=[]
    class Capture(QObject):
        closed=Signal()
        def __init__(self,*args,**kwargs):
            super().__init__();captures.append(self)
        def show(self):pass
        def close(self):self.closed.emit()
    monkeypatch.setattr('observer_assist.hud_library.ObsCaptureWindow',Capture)
    monkeypatch.setattr('observer_assist.hud_manager.PanoramaTelemetryServer',partial(PanoramaTelemetryServer,port=0))
    window=HudManager(settings,hud_directory=tmp_path/'HUDs')
    try:
        checkbox=window.hud_library.desktop_overlay
        assert not checkbox.isChecked()
        window.hud_library.obs_capture.click()
        assert len(captures)==1 and window.hud_library._obs_capture is captures[0]
        assert not checkbox.isChecked() and window._desktop_hud is None
        factory.assert_not_called()
        window.json_mode.click(); window.hud_mode.click()
        assert window.hud_library._obs_capture is captures[0]
        assert not checkbox.isChecked() and window._desktop_hud is None
        window.hud_library.obs_capture.click()
        assert window.hud_library._obs_capture is None
        checkbox.setChecked(True)
        window.hud_library.obs_capture.click()
        window.hud_library.obs_capture.click()
        assert checkbox.isChecked() and window._desktop_hud is layer
        factory.assert_called_once()
        assert settings.value('desktopHudEnabled',False,type=bool)
    finally:window.close()
