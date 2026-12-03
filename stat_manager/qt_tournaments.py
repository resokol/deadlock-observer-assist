"""Tournament setup and match assignment dialogs."""

import re
from sqlite3 import Error as SqliteError

from PySide6.QtWidgets import (
    QComboBox, QDialog, QDialogButtonBox, QFormLayout, QLineEdit, QPlainTextEdit, QPushButton,
)

from .qt_widgets import label, options
from .source_tv import validate_match_id


ERRORS = {
    'Enter a tournament name.': 'Введите название турнира.',
    'Tournament not found.': 'Турнир не найден.',
    'A tournament with this name already exists.': 'Турнир с таким названием уже существует.',
    'Enter a team name.': 'Введите название команды.',
    'Enter valid Steam Account IDs or SteamID64 values.': 'Укажите корректные Steam Account ID или SteamID64.',
    'A Steam account is already registered with another team in this tournament.':
        'В этом турнире аккаунт Steam уже зарегистрирован в другой команде.',
    'Team not found in this tournament.': 'Команда не найдена в этом турнире.',
    'A team with this name already exists.': 'Команда с таким названием уже существует.',
    'Enter at least one Match ID.': 'Укажите хотя бы один Match ID.',
    'One or more matches are missing from local history.': 'В локальной истории нет одного или нескольких матчей.',
    'Select two different teams from this tournament.': 'Выберите две разные команды этого турнира.',
}


def identity_choices(rows):
    return [(row['id'], row['name']) for row in rows]


def choice():
    field = QComboBox()
    field.setProperty('i18nUserData', True)
    return field


class TournamentDialog(QDialog):
    def __init__(self, parent, store, translate, title):
        super().__init__(parent)
        self.store, self.t = store, translate
        self.setWindowTitle(self.t(title))
        self.setMinimumWidth(420)
        self.form = QFormLayout(self)
        self.error = label('', subtle=True)

    def finish(self, submit):
        self.form.addRow(self.error)
        buttons = QDialogButtonBox()
        buttons.addButton(self.t('Сохранить'), QDialogButtonBox.ButtonRole.AcceptRole).setObjectName('primary')
        buttons.addButton(self.t('Отмена'), QDialogButtonBox.ButtonRole.RejectRole)
        buttons.accepted.connect(submit)
        buttons.rejected.connect(self.reject)
        self.form.addRow(buttons)

    def save(self, fn):
        try:
            value = fn()
        except ValueError as error:
            self.error.setText(self.t(ERRORS.get(str(error), str(error))))
        except SqliteError:
            self.error.setText(self.t('Не удалось сохранить изменения в истории.'))
        else:
            self.accept()
            return value
        return None


class TournamentSetupDialog(TournamentDialog):
    def __init__(self, parent, store, translate, tournament_id=None):
        super().__init__(parent, store, translate, 'Настройка турниров')
        self.tournament = choice()
        self.team = choice()
        self.tournament_name = QLineEdit()
        self.team_name = QLineEdit()
        self.accounts = QPlainTextEdit()
        self.accounts.setPlaceholderText(self.t('Steam Account ID или SteamID64, по одному на строку'))
        self.accounts.setMaximumHeight(140)
        self.form.addRow(self.t('Турнир'), self.tournament)
        self.form.addRow(self.t('Название турнира'), self.tournament_name)
        self.form.addRow(self.action('Сохранить турнир', self.save_tournament))
        self.form.addRow(self.t('Команда'), self.team)
        self.form.addRow(self.t('Название команды'), self.team_name)
        self.form.addRow(self.t('Состав'), self.accounts)
        self.save_team_button = self.action('Сохранить команду', self.save_team)
        self.form.addRow(self.save_team_button)
        self.form.addRow(self.error)
        self.form.addRow(self.action('Закрыть', self.accept))
        self.tournament.currentIndexChanged.connect(self.show_tournament)
        self.team.currentIndexChanged.connect(self.show_team)
        self.changed = False
        self.load(tournament_id)

    def action(self, caption, callback):
        button = QPushButton(self.t(caption))
        button.clicked.connect(callback)
        return button

    def load(self, tournament_id):
        options(self.tournament, [(None, self.t('Новый турнир')), *identity_choices(self.store.tournaments())],
                tournament_id)
        self.show_tournament()

    def show_tournament(self):
        key = self.tournament.currentData()
        self.tournament_name.setText(self.tournament.currentText() if key else '')
        self.teams = {row['id']: row for row in self.store.tournament_teams(key, active_only=True)} if key else {}
        options(self.team, [(None, self.t('Новая команда')), *identity_choices(self.teams.values())])
        self.show_team()

    def show_team(self):
        current = self.teams.get(self.team.currentData())
        for widget in (self.team, self.team_name, self.accounts, self.save_team_button):
            widget.setEnabled(bool(self.tournament.currentData()))
        self.team_name.setText(current['name'] if current else '')
        self.accounts.setPlainText('\n'.join(current['accounts']) if current else '')

    def apply(self, operation):
        try:
            key = operation()
        except ValueError as error:
            self.error.setText(self.t(ERRORS.get(str(error), str(error))))
            return None
        except SqliteError:
            self.error.setText(self.t('Не удалось сохранить изменения в истории.'))
            return None
        self.error.clear()
        self.changed = True
        return key

    def save_tournament(self):
        key = self.apply(lambda: self.store.save_tournament(self.tournament_name.text(),
                                                           self.tournament.currentData()))
        if key:
            self.load(key)

    def save_team(self):
        event = self.tournament.currentData()
        key = self.apply(lambda: self.store.save_team(event, self.team_name.text(),
                                                       self.accounts.toPlainText().split(),
                                                       self.team.currentData()))
        if key:
            self.show_tournament()
            self.team.setCurrentIndex(self.team.findData(key))


class MatchAssignmentDialog(TournamentDialog):
    def __init__(self, parent, store, translate, match=None, tournament_id=None):
        super().__init__(parent, store, translate, 'Турнир для матчей…')
        self.ids = QLineEdit(match['match_id'] if match else '')
        self.ids.setPlaceholderText(self.t('Match ID через пробел или запятую'))
        self.form.addRow('Match ID', self.ids)
        self.tournament = choice()
        self.amber = choice()
        self.sapphire = choice()
        self.form.addRow(self.t('Турнир'), self.tournament)
        self.form.addRow('Amber', self.amber)
        self.form.addRow('Sapphire', self.sapphire)
        self.form.addRow(label(self.t('Для матчей со сменой сторон оставьте обе команды на автоопределении или настройте игры по одной.'), subtle=True))
        self.tournament.currentIndexChanged.connect(self.load_sides)
        options(self.tournament, [(0, self.t('Обычные матчи')), *identity_choices(store.tournaments())],
                (match.get('tournament_id') or 0) if match else tournament_id)
        self.load_sides()
        if match and match.get('teams_manual'):
            self.amber.setCurrentIndex(max(0, self.amber.findData(match.get('amber_team_id'))))
            self.sapphire.setCurrentIndex(max(0, self.sapphire.findData(match.get('sapphire_team_id'))))
        self.finish(self.submit)

    def load_sides(self):
        tournament_id = self.tournament.currentData()
        values = [(None, self.t('По составам'))]
        if tournament_id:
            values.extend(identity_choices(self.store.tournament_teams(tournament_id)))
        for field in (self.amber, self.sapphire):
            field.setEnabled(bool(tournament_id))
            options(field, values)

    def submit(self):
        def assign():
            ids = [validate_match_id(part) for part in re.split(r'[\s,;]+', self.ids.text().strip()) if part]
            self.store.assign_matches(ids, self.tournament.currentData(), amber_team_id=self.amber.currentData(),
                                      sapphire_team_id=self.sapphire.currentData())
        self.save(assign)
