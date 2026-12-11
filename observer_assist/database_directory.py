"""Select a local database directory without overwriting any existing history."""

from contextlib import closing
from pathlib import Path
import shutil
import sqlite3
import tempfile

ACTIVE = 'DatabaseDirectory'
PENDING = 'PendingDatabaseDirectory'


def _path(value):
    return Path(value).expanduser().resolve()


def _sync(settings):
    settings.sync()
    if hasattr(settings, 'status') and settings.status().value != 0:
        raise OSError('Could not save database directory settings.')


def storage_settings(product):
    from PySide6.QtCore import QSettings
    # Shared with the interactive Inno Setup database-directory page.
    return QSettings('DeadlockManagers', product)


def _copy_database(source, target):
    # SQLite's online backup includes committed WAL pages. A raw file copy
    # would silently discard those pages on some shutdown/recovery paths.
    with closing(sqlite3.connect(source.as_uri()+'?mode=ro', uri=True, timeout=10)) as old:
        with closing(sqlite3.connect(target)) as new:
            old.backup(new)
            if new.execute('PRAGMA quick_check').fetchall() != [('ok',)]:
                raise sqlite3.DatabaseError('Database copy failed its integrity check.')
            new.execute('PRAGMA journal_mode=DELETE')


class DatabaseDirectory:
    def __init__(self, settings, default, *, databases, folders=(), archives=False):
        self.settings = settings
        self.default = _path(default)
        configured = settings.value(ACTIVE, '', type=str)
        self.current = _path(configured) if configured else self.default
        self.databases = tuple(databases)
        self.folders = tuple(folders)
        self.archives = archives
        self.error = ''
        self.configured = bool(configured)

    @property
    def pending(self):
        return self.settings.value(PENDING, '', type=str)

    def validate_target(self, target):
        target = _path(target)
        if target == self.current:
            return target
        if target in self.current.parents or any(
                target == self.current / name or self.current / name in target.parents
                for name in self.folders):
            raise ValueError('Select a separate empty directory, not a parent of the current database.')
        if target.exists() and (not target.is_dir() or any(target.iterdir())):
            raise ValueError('The selected database directory must be empty. Existing files will not be overwritten.')
        return target

    def request(self, target):
        target = self.validate_target(target)
        if target == self.current:
            self.settings.remove(PENDING)
        else:
            self.settings.setValue(PENDING, str(target))
        _sync(self.settings)

    def prepare(self):
        # A configured drive which is disconnected must not open a new empty
        # default database. Report the problem and keep the saved location.
        if self.configured and not self.current.is_dir():
            raise OSError(f'Database directory is unavailable: {self.current}')
        pending = self.pending
        if pending:
            try:
                self._migrate(self.validate_target(pending))
            except (OSError, ValueError, sqlite3.Error) as error:
                self.error = str(error)
        self.current.mkdir(parents=True, exist_ok=True)
        return self.current

    def _migrate(self, target):
        if target == self.current:
            self.settings.remove(PENDING)
            _sync(self.settings)
            return
        # Stage the entire copy on the destination volume before publishing.
        # Never delete or modify the original database, even when a copy fails.
        target.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix='.deadlock-db-', dir=target.parent) as staging:
            stage = Path(staging) / 'data'
            stage.mkdir()
            for name in self.databases:
                source = self.current / name
                if source.is_file():
                    _copy_database(source, stage / name)
                elif source.exists():
                    raise OSError(f'Expected database file: {source}')
            for name in self.folders:
                source = self.current / name
                if source.exists():
                    shutil.copytree(source, stage / name)
            if self.archives:
                for source in self.current.glob('snapshots*.jsonl*'):
                    if source.is_file():
                        shutil.copy2(source, stage / source.name)
            # A directory chosen in the folder picker may already exist;
            # rmdir only succeeds if it is still completely empty.
            if target.exists():
                target.rmdir()
            stage.rename(target)
        original = self.settings.value(ACTIVE, '', type=str)
        try:
            self.settings.setValue(ACTIVE, str(target))
            self.settings.remove(PENDING)
            _sync(self.settings)
        except OSError:
            if original:
                self.settings.setValue(ACTIVE, original)
            else:
                self.settings.remove(ACTIVE)
            self.settings.setValue(PENDING, str(target))
            raise
        self.current = target
        self.configured = True


def choose_database_directory(parent, storage, tr):
    from PySide6.QtWidgets import QFileDialog, QMessageBox
    target = QFileDialog.getExistingDirectory(parent, tr('Папка базы данных'),
                                              str(storage.current))
    if not target:
        return
    try:
        storage.request(target)
    except (OSError, ValueError) as error:
        QMessageBox.warning(parent, tr('Папка базы данных'), str(error))
        return
    if storage.pending:
        QMessageBox.information(parent, tr('Папка базы данных'),
            tr('Закройте все окна этого менеджера и запустите его снова. '
               'База и резервные копии будут скопированы в новую папку. '
               'Исходные данные останутся на месте.'))
    else:
        QMessageBox.information(parent, tr('Папка базы данных'), tr('Используется текущая папка.'))


def database_directory_controls(parent, storage, tr):
    from PySide6.QtCore import Qt, QUrl
    from PySide6.QtGui import QDesktopServices
    from PySide6.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QMessageBox, QSizePolicy
    panel = QWidget(parent)
    layout = QVBoxLayout(panel)
    layout.setContentsMargins(0,0,0,0)
    current = QLabel()
    current.setTextFormat(Qt.TextFormat.PlainText)
    current.setWordWrap(True)
    # Long Windows database paths must not force the workspace wider.
    current.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
    current.setProperty('i18nUserData',True)
    current.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    layout.addWidget(current)
    buttons = QHBoxLayout()
    change = QPushButton('Папка БД…')
    change.setObjectName('databaseDirectoryButton')
    browse = QPushButton('Открыть папку БД')
    buttons.addWidget(change)
    buttons.addWidget(browse)
    layout.addLayout(buttons)

    def refresh():
        text = tr('Папка базы данных') + ': ' + str(storage.current)
        if storage.pending:
            text += '\n' + tr('После перезапуска') + ': ' + storage.pending
        if storage.error:
            text += '\n' + tr('Не удалось перенести базу; используется прежняя папка.') + ' ' + storage.error
        current.setText(text)
        current.setToolTip(text)

    def choose():
        choose_database_directory(parent, storage, tr)
        refresh()

    def open_folder():
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(storage.current))):
            QMessageBox.warning(parent,tr('Папка базы данных'),str(storage.current))

    change.clicked.connect(choose)
    browse.clicked.connect(open_folder)
    refresh()
    # Update translated fixed captions and path labels without altering actual paths.
    if hasattr(parent,'language'):
        def language_changed(*_):
            change.setText(tr('Папка БД…'))
            browse.setText(tr('Открыть папку БД'))
            refresh()
        parent.language.languageChanged.connect(language_changed)
        language_changed()
    return panel
