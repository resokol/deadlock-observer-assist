"""Stage the exact offline POV build or the current standalone Stat Manager for freezing."""

import argparse
from hashlib import file_digest
from pathlib import Path
from shutil import copy2, copyfileobj, copytree
from zipfile import ZipFile

from observer_assist.activation import activation_origin
from observer_assist.companion_update import DEVELOPMENT_VERSIONS
from observer_assist.release_security import decode
from observer_assist.release_update import https_url


ROOT = Path(__file__).resolve().parents[2]
POV_285_SHA = 'ebf72b07777666a84eea252eabbda5d2b25aaacacf9a3bdb4c19e7e3fd9658da'
SHARED = ('__init__.py', 'activation.py', 'activation_access.py', 'device_key.py',
          'companion_update.py', 'release_update.py', 'release_security.py',
          'i18n.py', 'i18n_qt.py', 'update_progress_qt.py')


def unpack_pov(source, destination):
    with source.open('rb') as stream:
        if file_digest(stream, 'sha256').hexdigest() != POV_285_SHA:
            raise ValueError('Use the original POV Manager 2.8.5 offline ZIP.')
    with ZipFile(source) as archive:
        for item in archive.infolist():
            parts = Path(item.filename).parts
            if item.is_dir() or len(parts) < 3 or parts[:1] != ('POV-Manager',):
                continue
            if parts[1] not in ('observer_assist', 'Resources', 'tests'):
                continue
            target = destination.joinpath(*parts[1:])
            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(item) as original, target.open('wb') as staged:
                copyfileobj(original, staged)
        for name in ('setup_runtime.py', 'start_portable.py'):
            (destination / name).write_bytes(archive.read('POV-Manager/' + name))


def replace_once(path, current, replacement):
    text = path.read_text(encoding='utf-8')
    if text.count(current) != 1:
        raise ValueError(f'Unexpected contents of {path.name}.')
    path.write_text(text.replace(current, replacement), encoding='utf-8')


def stage(product, destination, key, channel, license_key, activation, pov_archive=None, *, without_activation=False):
    if len(decode(key)) != 32:
        raise ValueError('Invalid update public key.')
    if len(decode(license_key)) != 32 or key == license_key:
        raise ValueError('Invalid activation public key.')
    channel = https_url(channel)
    activation = activation_origin(activation)
    destination.mkdir(parents=True, exist_ok=False)
    package = destination / 'observer_assist'
    if product == 'dpm':
        entry = 'observer_assist.pov_manager'
        unpack_pov(pov_archive, destination)
        copy2(ROOT / 'observer_assist/companion_update_qt.py', package)
        copy2(ROOT / 'observer_assist/windows_paste.py', package)
        copy2(ROOT / 'observer_assist/activation_ui.py', package)
        copy2(ROOT / 'observer_assist/assets/dpm.ico', package / 'assets')
        from release.windows.pov_match_transition import patch_match_transition

        patch_match_transition(package, replace_once)
        for name in ('test_pov_camera_match_transition.py', 'test_pov_desk_refresh.py'):
            copy2(Path(__file__).with_name('pov_tests') / name, destination / 'tests')
        replace_once(package / 'pov_manager.py', "/ 'dhm.ico'", "/ 'dpm.ico'")
        replace_once(package / 'pov_manager.py', '    app = QApplication(sys.argv[:1])\n',
                     '''    from .windows_paste import install_windows_paste

    app = QApplication(sys.argv[:1])
    install_windows_paste(app)
''')
        if not without_activation:
            replace_once(package / 'pov_manager.py', '    window = RosterDesk(settings)\n',
                         '''    from .companion_update_qt import CompanionUpdates, authorize_pov
    access = authorize_pov(settings)
    if access is None:
        instance.close()
        return 0
    window = RosterDesk(settings)
    window.findChild(CompanionUpdates).attach_license(access)
''')
        replace_once(package / 'pop_roster_desk.py', "        self.setWindowTitle('Pop Manager 2.8.5')\n", '')
        replace_once(package / 'pop_roster_desk.py', '        layout.addWidget(heading)\n',
                     '''        from .companion_update_qt import CompanionUpdates

        title_bar = QHBoxLayout()
        title_bar.addWidget(heading, 1)
        updates = CompanionUpdates('dpm', self.settings, self)
        self.setWindowTitle(f'Deadlock POV Manager {updates.release["version"]}')
        title_bar.addWidget(updates)
        layout.addLayout(title_bar)
''')
        from release.windows.pov_desk import patch_pov_desk

        copy2(ROOT / 'observer_assist/hud_theme.py', package)
        patch_pov_desk(package, replace_once)
        from release.windows.pov_file_nicknames import patch_file_nicknames, adapt_original_tests

        patch_file_nicknames(package, replace_once)
        adapt_original_tests(destination / 'tests', replace_once)
        copy2(Path(__file__).with_name('pov_tests') / 'test_pov_file_nicknames.py', destination / 'tests')
        from release.windows.pov_lan import patch_pov_lan, adapt_pov_lan_tests

        patch_pov_lan(package, replace_once)
        adapt_pov_lan_tests(destination / 'tests', replace_once)
        copy2(Path(__file__).with_name('pov_tests') / 'test_pov_lan.py', destination / 'tests')
    else:
        entry = 'stat_manager.stat_manager_ui'
        package.mkdir()
        copytree(ROOT / 'stat_manager', destination / 'stat_manager', ignore=lambda _, names: {
            name for name in names if name == '__pycache__'
        })
        for name in ('match_lifecycle.py', 'final_winner.py', 'match_stats.py', 'match_analytics.py', 'json_transport.py', 'broadcast_tables.py', 'fight_recap.py', 'hero_stats.py', 'pov_match_data.py',
                     'activation_ui.py', 'companion_update_qt.py', 'hud_theme.py', 'windows_paste.py',
                     'hud_sync.py', 'tournament_result_sync.py', 'tournaments.py', 'broadcast_competition.py',
                     'hud_export.py', 'tournament_analytics.py', 'tournament_live_context.py', 'dsm_overlay_history.py', 'roster_sheet.py', 'roster_import_qt.py', 'database_directory.py'):
            copy2(ROOT / 'observer_assist' / name, package)
    (package / 'assets').mkdir(exist_ok=True)
    for icon in (ROOT / 'observer_assist/assets').glob('control-*.svg'):
        copy2(icon, package / 'assets')
    for name in SHARED:
        copy2(ROOT / 'observer_assist' / name, package)
    release = {'product': product, 'version': DEVELOPMENT_VERSIONS[product], 'channel': channel,
               'updateKey': key, 'licenseKey': license_key, 'activation': activation}
    if without_activation:
        release['activationRequired'] = False
    (package / '_companion_release.py').write_text(f'RELEASE = {release!r}\n', encoding='utf-8')
    (destination / 'manager_entry.py').write_text(f'from {entry} import main\n', encoding='utf-8')
    copy2(ROOT / 'release/windows/companion_launcher.py', destination / 'launcher.py')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('product', choices=DEVELOPMENT_VERSIONS)
    parser.add_argument('destination', type=Path)
    parser.add_argument('--key', required=True)
    parser.add_argument('--channel', required=True)
    parser.add_argument('--license-key', required=True)
    parser.add_argument('--activation', required=True)
    parser.add_argument('--pov-archive', type=Path)
    parser.add_argument('--without-activation', action='store_true')
    args = parser.parse_args()
    if args.product == 'dpm' and args.pov_archive is None:
        parser.error('--pov-archive is required for DPM')
    stage(args.product, args.destination, args.key, args.channel, args.license_key, args.activation, args.pov_archive,
          without_activation=args.without_activation)


if __name__ == '__main__':
    main()
