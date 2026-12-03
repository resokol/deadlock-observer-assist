"""One-file native game-final preview and an explicit, non-destructive save."""

from datetime import datetime
from pathlib import Path
from sqlite3 import Error as SqliteError

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QVBoxLayout

from .final_match_file import parse_final_match_file
from .qt_widgets import label, table_view


_STATUS = {
    'new': 'Финал проверен. Для сохранения нажмите «Импортировать».',
    'duplicate': 'Этот финальный снимок уже сохранён. Дубликат не добавлен.',
    'conflict': 'Финальный снимок с таким ID уже содержит другие данные. Сохранённый снимок не изменён.',
}
_SIDES = {2: 'Янтарные', 3: 'Сапфировые'}
_COLUMNS = (
    'Команда', 'Игрок', 'Герой', 'Убийства', 'Смерти', 'Ассисты', 'Души',
    'Урон героям', 'Урон объектам', 'Лечение',
)


class FinalMatchImportDialog(QDialog):
    def __init__(self, store, filename, translate, parent=None):
        super().__init__(parent)
        self.store, self.t = store, translate
        self.document = self.report = None
        self.imported = False
        self.setWindowTitle(self.t('Импорт финала матча из файла…'))
        self.resize(960, 520)
        layout = QVBoxLayout(self)
        layout.addWidget(label(self.t('Автоматически сохранённые финальные данные игры. Не изменяют результаты турнира.'), subtle=True))
        self.filename = label(Path(filename).name, subtle=True)
        self.filename.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self.filename)
        self.summary = label('', subtle=True)
        self.summary.setTextFormat(Qt.TextFormat.PlainText)
        self.summary.setProperty('i18nUserData', True)
        layout.addWidget(self.summary)
        self.table = table_view(self)
        layout.addWidget(self.table, 1)
        self.status = label('', subtle=True)
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setProperty('i18nUserData', True)
        layout.addWidget(self.status)
        buttons = QDialogButtonBox()
        self.apply_button = buttons.addButton(self.t('Импортировать'), QDialogButtonBox.ButtonRole.ActionRole)
        self.apply_button.setObjectName('primary')
        self.apply_button.clicked.connect(self.apply)
        buttons.addButton(self.t('Закрыть'), QDialogButtonBox.ButtonRole.RejectRole)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.apply_button.setEnabled(False)
        self.preview(filename)

    def preview(self, filename):
        self.document = self.report = None
        self.apply_button.setEnabled(False)
        try:
            if self.store is None:
                raise ValueError('История недоступна. Импорт отключён.')
            self.document = parse_final_match_file(filename)
            self.report = self.store.preview_final_match_file(self.document)
        except (ValueError, OSError, SqliteError) as error:
            self.document = None
            self.report = None
            self.status.setText(self.t('Не удалось проверить файл: {error}', error=self.t(str(error))))
            return
        record = self.document['records'][0]
        snapshot = record['snapshot']
        winner = self.t(_SIDES[snapshot['winningSide']]) if snapshot.get('winningSide') in _SIDES else '—'
        for team in snapshot['teams']:
            if team['side'] == snapshot.get('winningSide') and team.get('name'):
                winner = str(team['name'])
                break
        try:
            stamp = datetime.fromtimestamp(record['observedAt']).isoformat(sep=' ', timespec='seconds')
        except (OSError, OverflowError, ValueError):
            stamp = '—'
        heading = self.t('Матч #{match_id} · {clock} · {date}', match_id=snapshot['matchId'],
                         clock=snapshot.get('gameClock') or '—', date=stamp)
        self.summary.setText(heading + '\n' + self.t('Победитель') + ': ' + winner)
        rows = [
            (team.get('name') or self.t(_SIDES[team['side']]), player.get('name'), player.get('hero') or player.get('heroId'),
             player.get('kills'), player.get('deaths'), player.get('assists'), player.get('souls'),
             player.get('heroDamage'), player.get('objectiveDamage'), player.get('healing', player.get('heroHealing')))
            for team in snapshot['teams'] for player in team['players'] if player is not None
        ]
        self.table.model().replace(tuple(map(self.t, _COLUMNS)), rows)
        self.status.setText(self.t(_STATUS[self.report['status']]))
        self.apply_button.setEnabled(self.report['status'] == 'new')

    def apply(self):
        if self.document is None or not self.report or self.report['status'] != 'new':
            return
        self.apply_button.setEnabled(False)
        try:
            count = self.store.import_final_match_file(self.document)
        except (ValueError, OSError, SqliteError) as error:
            try:
                self.report = self.store.preview_final_match_file(self.document)
            except (ValueError, OSError, SqliteError):
                self.report = None
            self.status.setText(self.t('Не удалось импортировать: {error}', error=self.t(str(error))))
            return
        self.report = {'matchId': self.report['matchId'], 'status': 'duplicate'}
        self.imported = bool(count)
        self.status.setText(self.t('Финал матча сохранён. Откройте «История» → «HUD» → «Финальные снимки HUD…».')
                            if count else self.t(_STATUS['duplicate']))
