"""Prepare the selected graphics for a game started by Deadlock Mod Manager."""

from hashlib import sha256
import os
import re
from tempfile import TemporaryDirectory
from pathlib import Path

from . import panorama_mount, panorama_search_path, steam
from .build_panorama_health import (
    ADDON_SCRIPT, STOCK_LAYOUT, _layout_resource, read_resource, read_vpk, write_resource, write_vpk,
)


SESSION_SCRIPT = 'panorama/scripts/dhm_external_sampler.vts_c'
SESSION_LAYOUT = 'panorama/layout/dhm_external_session.vxml_c'


def build_session_pack(selected, cache):
    # DMM may put its own profile first when Play is clicked. Its read-only mod
    # can still load these two distinct resources later in the same search path.
    fingerprint = sha256(b'dhm-external-v1\0' + selected.read_bytes()).hexdigest()
    target = cache / fingerprint / 'external-session.vpk'
    if target.is_file():
        return target
    files = read_vpk(selected, None)
    kind, blocks = read_resource(files[ADDON_SCRIPT])
    original = b'$.GetContextPanel()'
    root = b"""const doaExternalRoot = (() => {
        const context = $.GetContextPanel();
        for (let panel = context; panel; panel = panel.GetParent?.()) {
            if (panel.id === 'DhmExternalLoader') return panel.GetParent();
        }
        return context;
    })();
"""
    script = root + blocks[b'DATA'].replace(original, b'doaExternalRoot')
    files[SESSION_SCRIPT] = write_resource(kind, {**blocks, b'DATA': script})
    xml = f'<root><scripts><include src="s2r://{SESSION_SCRIPT}" /></scripts><Panel hittest="false" /></root>'
    files[SESSION_LAYOUT] = _layout_resource(files[STOCK_LAYOUT], xml.encode('utf-8'))
    target.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=target.parent) as temp:
        stage = Path(temp) / target.name
        write_vpk(stage, files)
        if read_vpk(stage, None) != files:
            raise ValueError('Не удалось проверить пакет активного профиля Mod Manager.')
        os.replace(stage, target)
    return target


def has_staged_data_mod(game):
    """DMM can write GameInfo only on Play, after already installing the VPK."""
    profiles = [p for p in game.glob('addons*/profile_*') if p.is_dir() and
                re.fullmatch(r'addons\d*', p.parent.name, flags=re.IGNORECASE)]
    if not profiles:
        return False
    shipped = panorama_mount.standalone_pack()
    if not shipped.is_file():
        return False
    payload = shipped.read_bytes()
    for profile in profiles:
        for candidate in profile.glob('*.vpk'):
            try:
                if (candidate.stat().st_size == len(payload) and candidate.read_bytes() == payload
                        or panorama_mount.legacy_standalone(candidate)):
                    return True
            except FileNotFoundError:
                continue  # The operator may have just changed or removed this profile.
    return False


class ExternalProfile:
    """Keep one owned session ready before external launch. Never edit a DMM profile."""
    def __init__(self):
        self.installed = None
        self.options = None
        self.receipt = None
        self.config_receipt = None

    def update(self, game, options):
        path = game / panorama_search_path.SESSION / 'pak88_dir.vpk'
        if options is None:
            if path.is_file() and not steam.is_deadlock_running():
                panorama_mount.restore(path)
            self.installed = self.options = self.receipt = self.config_receipt = None
            return
        config = game / 'gameinfo.gi'
        if self.installed == path and self.options == options and path.is_file() and self.receipt == panorama_mount._file_id(path):
            current = panorama_mount._file_id(config)
            if self.config_receipt == current:
                return
            if panorama_search_path.plan(game, private_only=True)[1] is None:
                self.config_receipt = current
                return
        if not (panorama_search_path.has_mod_profile(game) or has_staged_data_mod(game)):
            return
        if steam.is_deadlock_running():
            return
        selective, numbers, native = options
        installed = panorama_mount.mount(game, minimap_only=selective, numbers=numbers,
                                         native_hud=native, external=True)
        self.installed, self.options = installed, options
        self.receipt = panorama_mount._file_id(installed)
        self.config_receipt = panorama_mount._file_id(config)

    def close(self):
        if self.installed and self.installed.is_file() and not steam.is_deadlock_running():
            panorama_mount.restore(self.installed, 'external-session.vpk|' + self.receipt)
