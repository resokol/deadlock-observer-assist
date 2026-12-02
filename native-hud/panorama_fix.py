"""Preserve an unrecognized Deadlock add-on when applying native HUD modes."""
import hashlib
import os
from datetime import datetime
from functools import wraps
from pathlib import Path
from uuid import uuid4


CONFLICT = 'Пакет Panorama в папке игры изменён. Новый режим не применён.'
PACK = 'pak88_dir.vpk'
BACKUPS = 'constellation-panorama-backups'


def _digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').digest()


def _move_into_empty(source, target):
    """Move on the same volume, refusing to replace an existing destination."""
    if os.name == 'nt':
        os.rename(source, target)
    else:
        os.link(source, target)
        source.unlink()


def _backup_root(installed):
    return installed.parent.parent / BACKUPS


def _archive(installed, expected):
    if installed.is_symlink() or installed.is_junction() or not installed.is_file():
        raise RuntimeError('Сохранение поддерживает обычные файлы. Можно запустить игру с текущим пакетом.')
    root = _backup_root(installed)
    name = datetime.now().strftime('%Y-%m-%d_%H-%M-%S') + '_' + uuid4().hex[:8]
    backup = root / name / PACK
    backup.parent.mkdir(parents=True, exist_ok=False)
    try:
        _move_into_empty(installed, backup)
    except OSError:
        backup.parent.rmdir()
        raise
    if _digest(backup) != expected:
        # The file changed after the operator saw the dialog. Preserve the new
        # bytes as well if another writer has since occupied the game's slot.
        if not installed.exists():
            _move_into_empty(backup, installed)
            backup.parent.rmdir()
            raise RuntimeError('Пакет изменился во время выбора. Повторите запуск.')
        raise RuntimeError(f'Пакет изменился во время выбора. Его копия сохранена: {backup}')
    return backup


def _restore_backup(installed, backup, expected):
    """Exchange files without deleting the current pack or overwriting a race."""
    if backup.name != PACK or backup.parent.parent != _backup_root(installed) or not backup.is_file():
        raise ValueError('Выберите сохранённый пакет этого экземпляра Deadlock.')
    parked = None
    if expected is not None:
        parked = _archive(installed, expected)
    try:
        _move_into_empty(backup, installed)
    except OSError:
        if parked and not installed.exists():
            _move_into_empty(parked, installed)
        raise
    return parked


def _recover_mount(original, citadel, options, ask, check_stopped, report):
    try:
        return original(citadel, **options)
    except RuntimeError as error:
        if str(error) != CONFLICT:
            raise

    installed = Path(citadel) / 'addons' / PACK
    expected = _digest(installed) if ask else None
    choice = ask(installed) if ask else 'keep'
    if choice == 'keep':
        check_stopped()
        report('keep', None)
        # Native steam.launch_deadlock continues with its original Steam args.
        # None ensures no restore watcher is armed for the unrecognized pack.
        return None
    if choice != 'apply':
        report('cancel', None)
        raise RuntimeError('Запуск отменён.')

    check_stopped()
    backup = _archive(installed, expected)
    try:
        mounted = original(citadel, **options)
    except (OSError, RuntimeError, ValueError) as error:
        if not installed.exists():
            _move_into_empty(backup, installed)
            raise
        raise RuntimeError(f'{error}\nСохранённый пакет: {backup}. '
                           'Восстановление доступно через меню кнопки запуска.') from error
    report('apply', backup)
    return mounted


def install(manager):
    """Call on the native HudManager instance, after it has built its launch button."""
    from PySide6.QtCore import QTimer, Qt
    from PySide6.QtGui import QAction
    from PySide6.QtWidgets import QApplication, QInputDialog, QMessageBox
    from observer_assist import panorama_mount, steam

    if getattr(manager, '_constellation_panorama_installed', False):
        return

    def check_stopped():
        import subprocess
        try:
            running = steam.is_deadlock_running()
        except (OSError, subprocess.SubprocessError) as error:
            raise RuntimeError('Не удалось проверить, запущен ли Deadlock.') from error
        if running:
            raise RuntimeError('Закройте Deadlock перед изменением пакета Panorama.')

    def choose(path):
        box = QMessageBox(manager)
        box.setWindowTitle('Текущий пакет Panorama')
        box.setIcon(QMessageBox.Icon.Question)
        box.setText('Пакет в папке игры отличается от пакетов HUD Manager.')
        box.setInformativeText(
            'Можно запустить Deadlock с текущим пакетом или сохранить его отдельно '
            'и применить выбранный режим HUD. Вернуть сохранённый пакет можно через '
            'меню правой кнопки «Запустить Deadlock».')
        box.setDetailedText(str(path))
        keep = box.addButton('Запустить с текущим пакетом', QMessageBox.ButtonRole.AcceptRole)
        apply = box.addButton('Сохранить копию и применить режим', QMessageBox.ButtonRole.ActionRole)
        cancel = box.addButton('Отмена', QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(keep)
        box.setEscapeButton(cancel)
        def center():
            screen = QApplication.screenAt(manager.frameGeometry().center()) or manager.screen()
            if screen and box.isVisible():
                frame = box.frameGeometry()
                frame.moveCenter(screen.availableGeometry().center())
                box.move(frame.topLeft())
        QTimer.singleShot(0, center)
        box.exec()
        return 'keep' if box.clickedButton() is keep else 'apply' if box.clickedButton() is apply else 'cancel'

    def report(choice, backup):
        # The native launch callback writes its final status after mount returns.
        def update():
            status = manager.status.text()
            if choice == 'cancel':
                if 'Запуск отменён.' in status:
                    manager.status.setText('Запуск отменён.')
            elif choice == 'keep':
                if 'Steam' in status and not status.startswith('Ошибка запуска'):
                    manager.status.setText('Команда запуска передана Steam. Сохранён текущий пакет Panorama.')
            elif backup:
                manager.status.setText(status + '\nПредыдущий пакет Panorama сохранён: ' + str(backup))
        QTimer.singleShot(0, update)

    original = getattr(panorama_mount.mount, '_constellation_original', panorama_mount.mount)

    ask_on_conflict = False

    def launch_with_choice():
        nonlocal ask_on_conflict
        ask_on_conflict = True
        try:
            manager.launch_button.click()
        finally:
            ask_on_conflict = False

    @wraps(original)
    def mount(citadel, **options):
        return _recover_mount(original, citadel, options, choose if ask_on_conflict else None, check_stopped, report)

    def restore_saved():
        try:
            check_stopped()
            installed = steam.find_deadlock_citadel() / 'addons' / PACK
            saved = sorted(_backup_root(installed).glob('*/' + PACK), reverse=True)
            if not saved:
                QMessageBox.information(manager, 'Panorama', 'Сохранённых пакетов пока нет.')
                return
            names = [entry.parent.name for entry in saved]
            selection, ok = QInputDialog.getItem(manager, 'Восстановление Panorama',
                                                 'Выберите сохранённый пакет по дате и времени:', names, 0, False)
            if not ok:
                return
            backup = saved[names.index(selection)]
            expected = _digest(installed) if installed.exists() else None
            if QMessageBox.question(manager, 'Восстановление Panorama',
                                    'Вернуть выбранный пакет в папку игры? Текущий пакет будет сохранён отдельно.',
                                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                    QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
                return
            check_stopped()
            _restore_backup(installed, backup, expected)
            manager.status.show()
            manager.status.setText('Сохранённый пакет Panorama восстановлен.')
        except (OSError, RuntimeError, ValueError) as error:
            QMessageBox.warning(manager, 'Восстановление Panorama', str(error))

    choose_action = QAction('Выбрать действие при конфликте Panorama…', manager.launch_button)
    choose_action.triggered.connect(launch_with_choice)
    manager.launch_button.addAction(choose_action)
    action = QAction('Восстановить сохранённый пакет Panorama…', manager.launch_button)
    action.triggered.connect(restore_saved)
    manager.launch_button.addAction(action)
    manager.launch_button.setContextMenuPolicy(Qt.ContextMenuPolicy.ActionsContextMenu)
    mount._constellation_original = original
    panorama_mount.mount = mount
    manager._constellation_panorama_installed = True
