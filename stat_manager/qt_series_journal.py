"""Template-independent tournament journal; operator confirms series membership."""
from sqlite3 import Error as SqliteError
from datetime import datetime
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QAbstractItemView,QCheckBox,QComboBox,QDialog,QDialogButtonBox,
    QFormLayout,QHBoxLayout,QLabel,QLineEdit,QListWidget,QListWidgetItem,QMessageBox,QPushButton,
    QSpinBox,QTabWidget,QTableWidget,QTableWidgetItem,QVBoxLayout,QWidget,QHeaderView)
from .series_journal import TEAM_STATUSES

TEAM_CAPTIONS={'qualification':'Квалификация','qualified':'Прошла квалификацию',
               'eliminated':'Выбыла','main':'Основной этап'}
SERIES_CAPTIONS={'planned':'Запланирована','open':'Не завершена','finished':'Завершена',
                 'review':'Проверить','technical':'Техническая победа'}


def table(headers):
    view=QTableWidget(0,len(headers))
    view.setHorizontalHeaderLabels(headers)
    view.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    view.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    view.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    view.verticalHeader().hide()
    view.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
    view.horizontalHeader().setStretchLastSection(True)
    view.setAlternatingRowColors(True)
    return view


def fill(view, rows):
    view.setUpdatesEnabled(False)
    try:
        view.setRowCount(len(rows))
        for i,(ident,values) in enumerate(rows):
            for j,value in enumerate(values):
                cell=QTableWidgetItem(str(value))
                if j==0:cell.setData(Qt.ItemDataRole.UserRole,ident)
                view.setItem(i,j,cell)
    finally:view.setUpdatesEnabled(True)


class SeriesEditor(QDialog):
    def __init__(self,parent,store,tournament_id,translate,*,series=None,suggestion=None,default_stage=''):
        super().__init__(parent)
        self.store,self.tid,self.t=store,tournament_id,translate
        self.series=series or {}
        seed=series or suggestion or {}
        self.selected_ids=set(seed.get('match_ids',()))
        self.teams=store.team_statuses(tournament_id)
        self.maps=store.series_maps(tournament_id)
        self.setWindowTitle(self.t('Серия матчей'))
        self.resize(630,570)
        layout=QVBoxLayout(self)
        form=QFormLayout()
        self.title=QLineEdit(seed.get('title',''))
        self.title.setPlaceholderText(self.t('Необязательно: номер встречи или название'))
        self.stage=QComboBox();self.stage.setEditable(True)
        self.stage.addItems(list(dict.fromkeys((seed.get('season',default_stage),*store.tournament_stages(tournament_id)))))
        self.stage.setCurrentText(seed.get('season',default_stage))
        self.a=QComboBox();self.b=QComboBox()
        for combo,key in ((self.a,'team_a_id'),(self.b,'team_b_id')):
            combo.addItem(self.t('Выберите команду'),None)
            for team in self.teams:combo.addItem(team['name'],team['id'])
            combo.setCurrentIndex(max(0,combo.findData(seed.get(key))))
        self.best=QSpinBox();self.best.setRange(0,99);self.best.setSpecialValueText(self.t('Не указан'))
        self.best.setPrefix('BO');self.best.setValue(seed.get('best_of',0))
        self.finished=QCheckBox(self.t('Серия завершена (если формат не задан)'))
        self.finished.setChecked(bool(seed.get('finished')))
        self.technical=QComboBox()
        self.technical.setToolTip(self.t('Техническая победа без сыгранных карт'))
        form.addRow(self.t('Название серии'),self.title)
        form.addRow(self.t('Этап турнира'),self.stage)
        form.addRow(self.t('Команда A'),self.a)
        form.addRow(self.t('Команда B'),self.b)
        form.addRow(self.t('Формат'),self.best)
        form.addRow(self.finished)
        form.addRow(self.t('Техническая победа'),self.technical)
        layout.addLayout(form)
        hint=QLabel(self.t('Отметьте только карты одной встречи. Повторные встречи тех же команд создавайте отдельными сериями.'))
        hint.setWordWrap(True);layout.addWidget(hint)
        self.cards=QListWidget();self.cards.setSelectionMode(QAbstractItemView.SelectionMode.MultiSelection)
        layout.addWidget(self.cards,1)
        self.notice=QLabel();self.notice.setWordWrap(True);layout.addWidget(self.notice)
        buttons=QDialogButtonBox()
        self.save=buttons.addButton(self.t('Сохранить серию'),QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.addButton(self.t('Отмена'),QDialogButtonBox.ButtonRole.RejectRole)
        buttons.accepted.connect(self._save);buttons.rejected.connect(self.reject);layout.addWidget(buttons)
        self.a.currentIndexChanged.connect(self._reload)
        self.b.currentIndexChanged.connect(self._reload)
        self.stage.currentTextChanged.connect(self._reload)
        self._reload(initial=True)
        index=self.technical.findData(seed.get('technical_winner_id'))
        self.technical.setCurrentIndex(max(0,index))

    def _reload(self,*_,initial=False):
        if not initial:
            self.selected_ids={item.data(Qt.ItemDataRole.UserRole) for item in self.cards.selectedItems()}
        self.cards.clear()
        a,b=self.a.currentData(),self.b.currentData()
        stage=self.stage.currentText().strip()
        old=self.technical.currentData()
        self.technical.clear();self.technical.addItem(self.t('Нет'),None)
        for team in self.teams:
            if team['id'] in (a,b):self.technical.addItem(team['name'],team['id'])
        self.technical.setCurrentIndex(max(0,self.technical.findData(old)))
        for m in sorted(self.maps,key=lambda r:(r.get('played_at') or 0,r['match_id'])):
            if (m['season']!=stage or {m['amber_team_id'],m['sapphire_team_id']}!={a,b}
                    or m['series_id'] not in (None,self.series.get('id'))):continue
            played=datetime.fromtimestamp(m['played_at'],self.store.timezone).strftime('%d.%m %H:%M') if m.get('played_at') else '—'
            text=f"{m['match_id']} · {played} · {m.get('winner_team') or '—'}"
            item=QListWidgetItem(text);item.setData(Qt.ItemDataRole.UserRole,m['match_id'])
            self.cards.addItem(item);item.setSelected(m['match_id'] in self.selected_ids)
        unavailable=set(self.series.get('match_ids',()))-{self.cards.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.cards.count())}
        self.notice.setText(self.t('Некоторые ранее привязанные карты недоступны; сохранение обновит только выбранные связи.') if unavailable else '')
        self.save.setEnabled(bool(a and b and a!=b))

    def _save(self):
        ids=[self.cards.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.cards.count()) if self.cards.item(i).isSelected()]
        unavailable=set(self.series.get('match_ids',()))-{self.cards.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.cards.count())}
        if unavailable and QMessageBox.question(self,self.t('Серия матчей'),
                self.t('Удалить недоступные связи с картами? Данные матчей не будут удалены.'))!=QMessageBox.StandardButton.Yes:return
        try:
            self.store.save_series(self.tid,self.a.currentData(),self.b.currentData(),self.stage.currentText().strip(),
                self.best.value(),ids,title=self.title.text(),series_id=self.series.get('id'),
                finished=self.finished.isChecked(),technical_winner_id=self.technical.currentData())
        except (ValueError,OSError,SqliteError) as error:
            self.notice.setText(str(error));return
        self.accept()


class TournamentJournalDialog(QDialog):
    def __init__(self,parent,store,tournament_id,translate,stage=''):
        super().__init__(parent)
        self.store,self.tid,self.t,self.stage=store,tournament_id,translate,stage
        self.changed=False
        self.setWindowTitle(self.t('Журнал турнира'))
        self.resize(1020,690)
        layout=QVBoxLayout(self)
        label=QLabel(self.t('Карты хранятся независимо от серий. Сопоставляйте только реальные встречи; сетка не требуется.'))
        label.setWordWrap(True);layout.addWidget(label)
        tabs=QTabWidget();layout.addWidget(tabs,1)
        series=QWidget();sl=QVBoxLayout(series)
        self.series_table=table([self.t(x) for x in ('Серия','Этап','Команды','Формат','Счёт','Статус','Победитель','Match ID карт')])
        sl.addWidget(self.series_table,1)
        actions=QHBoxLayout()
        for caption,fn in (('Создать серию…',lambda _=False:self.edit()),('Изменить серию…',self.edit_selected),
                           ('Удалить серию…',self.remove_selected)):
            b=QPushButton(self.t(caption));b.clicked.connect(fn);actions.addWidget(b)
        sl.addLayout(actions)
        sl.addWidget(QLabel(self.t('Предложения по нескреплённым картам (пара и этап совпадают):')))
        self.suggestions=table([self.t(x) for x in ('Этап','Команды','Карт','Match ID карт')])
        sl.addWidget(self.suggestions,1)
        choose=QPushButton(self.t('Создать серию из выбранных карт…'))
        choose.clicked.connect(self.from_suggestion);sl.addWidget(choose)
        self.suggestions.cellDoubleClicked.connect(lambda *_:self.from_suggestion())
        self.series_table.cellDoubleClicked.connect(lambda *_:self.edit_selected())
        tabs.addTab(series,self.t('Серии'))
        teams=QWidget();tl=QVBoxLayout(teams)
        self.team_count=QLabel();tl.addWidget(self.team_count)
        self.search=QLineEdit();self.search.setPlaceholderText(self.t('Поиск команды…'));self.search.textChanged.connect(self.filter_teams)
        tl.addWidget(self.search)
        self.team_table=table([self.t('Команда'),self.t('Статус')])
        self.team_table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        tl.addWidget(self.team_table,1)
        row=QHBoxLayout()
        self.status=QComboBox()
        for value in TEAM_STATUSES:self.status.addItem(self.t(TEAM_CAPTIONS[value]),value)
        row.addWidget(self.status,1)
        apply=QPushButton(self.t('Применить к выбранным командам'));apply.clicked.connect(self.apply_status);row.addWidget(apply)
        tl.addLayout(row);tabs.addTab(teams,self.t('Команды'))
        self.notice=QLabel();self.notice.setWordWrap(True);layout.addWidget(self.notice)
        footer=QHBoxLayout()
        refresh=QPushButton(self.t('Обновить'));refresh.clicked.connect(self.refresh)
        close=QPushButton(self.t('Закрыть'));close.clicked.connect(self.accept)
        footer.addWidget(refresh);footer.addStretch(1);footer.addWidget(close);layout.addLayout(footer)
        self.refresh()

    def refresh(self):
        self.teams={r['id']:r for r in self.store.team_statuses(self.tid)}
        self.series=self.store.tournament_series(self.tid)
        self.groups=self.store.series_suggestions(self.tid)
        names=lambda r:' — '.join(self.teams.get(r[k],{}).get('name','—') for k in ('team_a_id','team_b_id'))
        fill(self.series_table,[(r['id'],(r['title'] or f"#{r['id']}",r['season'],names(r),
                 'BO'+str(r['best_of']) if r['best_of'] else '—',f"{r['score_a']}:{r['score_b']}",
                 self.t(SERIES_CAPTIONS[r['status']]),self.teams.get(r['winner_team_id'],{}).get('name',self.t('Ничья') if r['status']=='finished' else '—'),' '.join(r['match_ids']))) for r in self.series])
        fill(self.suggestions,[(i,(r['season'],names(r),len(r['match_ids']),' '.join(r['match_ids']))) for i,r in enumerate(self.groups)])
        count=sum(r['status'] in ('qualified','main') for r in self.teams.values())
        self.team_count.setText(self.t('Прошедших команд: {count} из {total}').format(count=count,total=len(self.teams)))
        self.filter_teams()

    def filter_teams(self,*_):
        query=self.search.text().casefold()
        fill(self.team_table,[(t['id'],(t['name'],self.t(TEAM_CAPTIONS[t['status']]))) for t in self.teams.values()
                              if query in t['name'].casefold()])

    @staticmethod
    def selected(view):
        rows=view.selectionModel().selectedRows()
        return [view.item(r.row(),0).data(Qt.ItemDataRole.UserRole) for r in rows]

    def edit(self,*,series=None,suggestion=None):
        dlg=SeriesEditor(self,self.store,self.tid,self.t,series=series,suggestion=suggestion,default_stage=self.stage)
        if dlg.exec()==QDialog.DialogCode.Accepted:self.changed=True;self.refresh()

    def edit_selected(self):
        ids=self.selected(self.series_table)
        if ids:self.edit(series=next(r for r in self.series if r['id']==ids[0]))

    def from_suggestion(self):
        ids=self.selected(self.suggestions)
        if ids:self.edit(suggestion=self.groups[ids[0]])

    def remove_selected(self):
        ids=self.selected(self.series_table)
        if not ids:return
        if QMessageBox.question(self,self.t('Удалить серию…'),self.t('Удалить только группировку? Все карты и статистика сохранятся.'))!=QMessageBox.StandardButton.Yes:return
        self.store.remove_series(self.tid,ids[0]);self.changed=True;self.refresh()

    def apply_status(self):
        selected=self.selected(self.team_table)
        if not selected:return
        try:self.store.set_team_status(self.tid,selected,self.status.currentData())
        except (ValueError,SqliteError) as error:self.notice.setText(str(error));return
        self.notice.clear();self.changed=True;self.refresh()
