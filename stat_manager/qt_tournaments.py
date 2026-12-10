"""Tournament setup and match assignment dialogs."""

import re
from sqlite3 import Error as SqliteError

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox, QDialog, QDialogButtonBox, QFormLayout, QLineEdit, QPlainTextEdit, QPushButton, QGridLayout, QLabel, QVBoxLayout, QScrollArea, QWidget, QSpinBox,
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
        self.win_points,self.loss_points=QSpinBox(),QSpinBox()
        for box,caption in ((self.win_points,'Очки за победу в серии'),(self.loss_points,'Очки за поражение в серии')):
            box.setRange(-(2**31),2**31-1)
            self.form.addRow(self.t(caption),box)
        self.form.addRow(self.action('Сохранить турнир', self.save_tournament))
        self.form.addRow(self.t('Команда'), self.team)
        self.form.addRow(self.t('Название команды'), self.team_name)
        self.form.addRow(self.t('Состав'), self.accounts)
        self.save_team_button = self.action('Сохранить команду', self.save_team)
        self.form.addRow(self.save_team_button)
        self.import_rosters_button=self.action('Импорт составов из таблицы…',self.import_rosters)
        self.form.addRow(self.import_rosters_button)
        self.review_rosters_button=self.action('Сопоставить ники сохранённого матча…',self.review_rosters)
        self.form.addRow(self.review_rosters_button)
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
        win,loss=self.store.tournament_scoring(key)
        self.win_points.setValue(win)
        self.loss_points.setValue(loss)
        self.teams = {row['id']: row for row in self.store.tournament_teams(key, active_only=True)} if key else {}
        options(self.team, [(None, self.t('Новая команда')), *identity_choices(self.teams.values())])
        self.show_team()

    def show_team(self):
        current = self.teams.get(self.team.currentData())
        for widget in (self.team, self.team_name, self.accounts, self.save_team_button,self.import_rosters_button,self.review_rosters_button):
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
                                                           self.tournament.currentData(),scoring=(self.win_points.value(),self.loss_points.value())))
        if key:
            self.load(key)

    def import_rosters(self):
        from observer_assist.roster_import_qt import RosterImportDialog
        event=self.tournament.currentData()
        if not event:return
        dialog=RosterImportDialog(self,existing=self.store.sheet_roster_entries(event))
        if dialog.exec()!=QDialog.DialogCode.Accepted:return
        result=self.apply(lambda:self.store.import_rosters(event,dialog.entries))
        if result is not None:
            self.show_tournament()
            self.error.setText(f"Добавлено команд: {result['teams']} · игроков: {result['players']} · обновлено: {result['updated']}")

    def review_rosters(self):
        event=self.tournament.currentData()
        if not event:return
        dialog=RosterReviewDialog(self,self.store,event)
        if dialog.exec()==QDialog.DialogCode.Accepted:
            self.changed=True
            self.show_tournament()

    def save_team(self):
        event = self.tournament.currentData()
        key = self.apply(lambda: self.store.save_team(event, self.team_name.text(),
                                                       self.accounts.toPlainText().split(),
                                                       self.team.currentData()))
        if key:
            self.show_tournament()
            self.team.setCurrentIndex(self.team.findData(key))


def needs_roster_review(match):
    return bool(match and match.get('tournament_id') and match.get('final') and (
        not match.get('amber_team_id') or not match.get('sapphire_team_id') or
        len(match.get('players',()))!=12 or any(not p.get('account_id') for p in match.get('players',()))))


class RosterReviewDialog(QDialog):
    """A single guided confirmation workspace; never changes match metrics."""
    def __init__(self,parent,store,event,*,match_id=None,only_pending=False):
        super().__init__(parent)
        self.store,self.event_id=store,event
        self.setWindowTitle('Подтверждение матча и составов')
        self.resize(1050,650)
        self.roster=store.sheet_roster_entries(event)
        self.teams={t['id']:t for t in store.tournament_teams(event,active_only=True)}
        self.matches={m['match_id']:m for m in store.matches(tournament_id=event)}
        self.account_fields={}
        self.mapping=[]
        self._drafts={}
        layout=QVBoxLayout(self)
        hint=QLabel('Выберите команды на игровых сторонах Amber и Sapphire. Выберите турнирный ник или введите новый. '
                    'Steam ID можно дописать только там, где игра его не передала.')
        hint.setWordWrap(True);layout.addWidget(hint)
        form=QFormLayout()
        self.match=choice();self.left=choice();self.right=choice()
        self.match.addItem('Выберите матч',None)
        for mid,m in reversed(list(self.matches.items())):
            if only_pending and not needs_roster_review(m) and mid!=str(match_id):continue
            self.match.addItem(f"{mid} · {m['amber_team'] or 'Amber'} — {m['sapphire_team'] or 'Sapphire'}",mid)
        for combo in (self.left,self.right):
            combo.addItem('Выберите команду',None)
            for tid,t in self.teams.items():combo.addItem(t['name'],tid)
            combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            combo.setMinimumContentsLength(15)
        form.addRow('Match ID',self.match);form.addRow('Amber · сторона 2',self.left);form.addRow('Sapphire · сторона 3',self.right)
        layout.addLayout(form)
        self.scroll=QScrollArea();self.scroll.setWidgetResizable(True)
        layout.addWidget(self.scroll,1)
        self.notice=QLabel();self.notice.setWordWrap(True);layout.addWidget(self.notice)
        buttons=QDialogButtonBox()
        self.save=buttons.addButton('Подтвердить состав матча',QDialogButtonBox.ButtonRole.AcceptRole)
        self.save.setObjectName('primary')
        buttons.addButton('Отмена',QDialogButtonBox.ButtonRole.RejectRole)
        buttons.accepted.connect(self._save);buttons.rejected.connect(self.reject);layout.addWidget(buttons)
        index=self.match.findData(str(match_id)) if match_id is not None else (1 if self.match.count()>1 else 0)
        self.match.setCurrentIndex(max(0,index))
        self.match.currentIndexChanged.connect(self._select)
        self.left.currentIndexChanged.connect(self._refresh)
        self.right.currentIndexChanged.connect(self._refresh)
        self._select()

    def _select(self,*_):
        self.mapping=[]
        self.account_fields={}
        self._drafts={}
        m=self.matches.get(self.match.currentData())
        for combo,field in ((self.left,'amber_team_id'),(self.right,'sapphire_team_id')):
            combo.blockSignals(True);combo.setCurrentIndex(max(0,combo.findData(m.get(field) if m else None)));combo.blockSignals(False)
        self._refresh()

    def _refresh(self,*_):
        from observer_assist.roster_sheet import nickname_score,key
        for p,combo in self.mapping:
            self._drafts[p['identity']]=(combo.property('rosterTeam'),combo.currentText(),
                self.account_fields[p['identity']].text())
        # A modal exec() starts a nested event loop. Deferred deletion of
        # widgets created before exec() can wait until the modal closes.
        # Detach the entire old content synchronously so ghost fields cannot
        # appear on top of the new grid, even during rapid team changes.
        old=self.scroll.takeWidget()
        if old is not None:
            old.hide();old.setParent(None);old.deleteLater()
        content=QWidget()
        self.grid=QGridLayout(content)
        self.grid.setContentsMargins(8,8,8,8)
        self.grid.setHorizontalSpacing(8)
        self.grid.setVerticalSpacing(5)
        for col,width,stretch in ((0,180,2),(1,155,1),(2,235,3)):
            self.grid.setColumnMinimumWidth(col,width)
            self.grid.setColumnStretch(col,stretch)
        self.scroll.setWidget(content)
        self.mapping=[];self.account_fields={}
        m=self.matches.get(self.match.currentData())
        self.notice.clear()
        if not m:self.save.setEnabled(False);return
        valid=bool(self.left.currentData() and self.right.currentData() and self.left.currentData()!=self.right.currentData())
        self.save.setEnabled(valid)
        for col,caption in enumerate(('Игрок в матче','Steam Account ID / SteamID64','Турнирный ник (можно ввести новый)')):
            heading=QLabel(caption);heading.setWordWrap(True)
            heading.setTextFormat(Qt.TextFormat.PlainText)
            self.grid.addWidget(heading,0,col)
        for i,p in enumerate(m['players'],1):
            side=p['side']; team=self.teams.get((self.left if side==2 else self.right).currentData())
            combo=choice();combo.addItem('— оставить игровой ник —',None)
            combo.setEditable(True);combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
            combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            combo.setMinimumContentsLength(18)
            combo.setProperty('rosterTeam',team['id'] if team else None)
            possible=[]
            account=int(p['account_id']) if p['account_id'] else None
            id_edit=QLineEdit(str(account or ''));id_edit.setReadOnly(bool(account));id_edit.setPlaceholderText('Ввести Steam ID')
            self.account_fields[p['identity']]=id_edit
            for entry in self.roster:
                if not team or key(entry.team)!=key(team['name']) or account and entry.account not in (None,account):
                    continue
                combo.addItem(entry.name,entry)
                score=3 if account and entry.account==account else nickname_score(p['name'],entry.name) if account else 0
                if score:possible.append((score,entry))
            if possible:
                best=max(score for score,_ in possible);top=[entry for score,entry in possible if score==best]
                if len(top)==1 and (best>=2 or len(possible)==1):
                    combo.setCurrentIndex(combo.findData(top[0]))
            draft=self._drafts.get(p['identity'])
            if draft:
                if not account:id_edit.setText(draft[2])
                if draft[0]==(team['id'] if team else None):combo.setCurrentText(draft[1])
            def use_registered(_index, box=combo, field=id_edit):
                entry=box.currentData()
                if not field.isReadOnly() and entry and entry.account and not field.text().strip():
                    field.setText(str(entry.account))
            combo.currentIndexChanged.connect(use_registered)
            raw=QLabel(f"{'Amber' if side==2 else 'Sapphire'} · {p['name']}")
            raw.setTextFormat(Qt.TextFormat.PlainText)
            raw.setWordWrap(True)
            raw.setToolTip(raw.text())
            combo.setEnabled(bool(team))
            self.grid.addWidget(raw,i,0);self.grid.addWidget(id_edit,i,1);self.grid.addWidget(combo,i,2)
            self.mapping.append((p,combo))

    def _save(self):
        from observer_assist.roster_sheet import RosterEntry,account_id,key
        selected=[];bindings=[]
        try:
            for p,combo in self.mapping:
                account=account_id(self.account_fields[p['identity']].text())
                if not p['account_id'] and account:
                    bindings.append((p['identity'],account))
                nickname=combo.currentText().strip()
                if not nickname or nickname=='— оставить игровой ник —':continue
                if not account:
                    raise ValueError(f"Укажите Steam ID для {p['name']} или оставьте игровой ник.")
                team=self.teams[(self.left if p['side']==2 else self.right).currentData()]
                if len(nickname)>120:raise ValueError('Турнирный ник слишком длинный.')
                selected.append(RosterEntry(team['name'],nickname,account))
            if len({(key(r.team),key(r.name)) for r in selected})!=len(selected):
                raise ValueError('Один турнирный ник выбран для нескольких игроков.')
            self.store.import_rosters(self.event_id,selected,match_binding=(self.match.currentData(),self.left.currentData(),self.right.currentData()),
                                      account_bindings=bindings)
        except (ValueError,SqliteError,KeyError) as error:
            self.notice.setText(str(error));return
        self.accept()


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
