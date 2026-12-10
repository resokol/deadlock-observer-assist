"""Tournament setup and match assignment dialogs."""

import re
from sqlite3 import Error as SqliteError

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox, QDialog, QDialogButtonBox, QFormLayout, QLineEdit,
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


def needs_roster_review(match):
    return bool(match and match.get('tournament_id') and match.get('final') and (
        not match.get('amber_team_id') or not match.get('sapphire_team_id') or
        len(match.get('players',()))!=12 or any(not p.get('account_id') for p in match.get('players',()))))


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
                (match.get('tournament_id') if match else None) or tournament_id or 0)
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
