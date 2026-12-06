"""Template-independent tournament journal; operator confirms series membership."""
from sqlite3 import Error as SqliteError
from datetime import datetime
from PySide6.QtCore import Qt, QSignalBlocker
from PySide6.QtWidgets import (QAbstractItemView,QCheckBox,QComboBox,QDialog,QDialogButtonBox,
    QFormLayout,QHBoxLayout,QInputDialog,QLabel,QLineEdit,QListWidget,QListWidgetItem,QMessageBox,QPushButton,
    QSpinBox,QTabWidget,QTableWidget,QTableWidgetItem,QVBoxLayout,QWidget,QHeaderView)
from .series_journal import TEAM_STATUSES

TEAM_CAPTIONS={'qualification':'Квалификация','qualified':'Прошла квалификацию',
               'eliminated':'Выбыла','main':'Основной этап'}
OUTCOME_CAPTIONS={'advanced':'Прошла / победитель','eliminated':'Выбыла','pending':'Проверить'}
RULE_CAPTIONS={'knockout':'Победители · поражение означает вылет',
               'decisive':'Победители решающих встреч',
               'top':'Топ-N по победам в сериях',
               'threshold':'N побед до M поражений'}
REASON_CAPTIONS={
    'no_results':'Нет подтверждённых результатов этого этапа.',
    'multiple_losses':'Есть команды с несколькими поражениями. Выберите другое правило.',
    'after_loss':'Есть встречи после поражения. Проверьте правило вылета или выберите решающие встречи.',
    'choose_decisive':'Выберите все решающие встречи, победители которых проходят дальше.',
    'overlap_decisive':'Команда не должна участвовать в двух решающих встречах.',
    'top_too_large':'Число проходящих должно быть меньше числа участвующих команд.',
    'tie':'Равенство побед на границе прохода. Нужны решающие встречи или иное правило.',
    'pending_teams':'Не для всех команд достигнут порог побед или поражений.',
    'no_advanced':'Нет ни одной прошедшей команды.'}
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
    def __init__(self,parent,store,tournament_id,translate,stage='', *, exclude_queue_id=None):
        super().__init__(parent)
        self.store,self.tid,self.t,self.stage=store,tournament_id,translate,stage
        self.changed=False
        self.exclude_queue_id=exclude_queue_id
        self.setWindowTitle(self.t('Журнал турнира'))
        self.resize(1020,690)
        layout=QVBoxLayout(self)
        stage_row=QHBoxLayout()
        stage_row.addWidget(QLabel(self.t('Этап турнира')))
        self.stage_selector=QComboBox()
        for value in dict.fromkeys((stage,*store.journal_stages(tournament_id))):
            self.stage_selector.addItem(value or self.t('Без этапа'),value)
        stage_row.addWidget(self.stage_selector,1)
        layout.addLayout(stage_row)
        tabs=QTabWidget();layout.addWidget(tabs,1)
        self.stage_tabs=tabs
        self.build_stage_results(tabs)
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
        self.team_table=table([self.t('Команда'),self.t('Статус квалификации'),self.t('Итог этапа')])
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
        self.stage_selector.currentIndexChanged.connect(self.change_stage)
        self.change_stage()

    def build_stage_results(self,tabs):
        page=QWidget();layout=QVBoxLayout(page)
        form=QFormLayout()
        self.rule=QComboBox()
        for key,caption in RULE_CAPTIONS.items():self.rule.addItem(self.t(caption),key)
        form.addRow(self.t('Правило прохода'),self.rule)
        self.bo1=QCheckBox(self.t('Несгруппированные карты считать отдельными BO1'))
        self.bo1.setToolTip(self.t('Для BO3 и выше сначала объедините карты в серии.'))
        form.addRow(self.bo1)
        self.top=QSpinBox();self.top.setRange(1,999);self.top.setValue(8)
        form.addRow(self.t('Сколько команд проходит'),self.top)
        self.wins=QSpinBox();self.wins.setRange(1,99);self.wins.setValue(2)
        self.losses=QSpinBox();self.losses.setRange(1,99);self.losses.setValue(2)
        thresholds=QWidget();threshold_row=QHBoxLayout(thresholds);threshold_row.setContentsMargins(0,0,0,0)
        threshold_row.addWidget(QLabel(self.t('Победы:')));threshold_row.addWidget(self.wins)
        threshold_row.addWidget(QLabel(self.t('Поражения:')));threshold_row.addWidget(self.losses);threshold_row.addStretch()
        form.addRow(self.t('Порог'),thresholds)
        self.thresholds=thresholds
        self.qualification=QCheckBox(self.t('Обновить список прошедших квалификацию для HUD'))
        form.addRow(self.qualification)
        self.result_form=form
        layout.addLayout(form)
        self.deciding_label=QLabel(self.t('Выберите все решающие встречи этого этапа:'))
        layout.addWidget(self.deciding_label)
        self.deciding=QListWidget()
        self.deciding.setSelectionMode(QAbstractItemView.SelectionMode.MultiSelection)
        self.deciding.setMaximumHeight(135)
        layout.addWidget(self.deciding)
        self.stage_table=table([self.t(x) for x in ('Команда','Побед','Поражений','Тех. побед','Тех. поражений','Итог этапа')])
        self.stage_table.setSortingEnabled(False)
        layout.addWidget(self.stage_table,1)
        self.stage_notice=QLabel();self.stage_notice.setWordWrap(True);layout.addWidget(self.stage_notice)
        self.forget_id=QPushButton(self.t('Исключить ошибочный Match ID…'))
        self.forget_id.clicked.connect(self.forget_pending_id)
        self.forget_id.hide()
        layout.addWidget(self.forget_id)
        self.stage_apply=QPushButton(self.t('Подтвердить итоги этапа'))
        self.stage_apply.setObjectName('primary')
        self.stage_apply.clicked.connect(self.confirm_stage);layout.addWidget(self.stage_apply)
        tabs.addTab(page,self.t('Итоги этапа'))
        self.preview=None;self._deciding_selection=None
        self.rule.currentIndexChanged.connect(self.rule_changed)
        self.bo1.toggled.connect(self.update_stage_preview)
        self.qualification.toggled.connect(self.update_stage_preview)
        for spin in (self.top,self.wins,self.losses):spin.valueChanged.connect(self.update_stage_preview)
        self.deciding.itemSelectionChanged.connect(self.deciding_changed)

    def change_stage(self,*_):
        self.stage=self.stage_selector.currentData() or ''
        self.saved=self.store.saved_stage_result(self.tid,self.stage)
        defaults=self.saved['settings'] if self.saved else {}
        qual='квалиф' in self.stage.casefold() or 'qualif' in self.stage.casefold()
        with QSignalBlocker(self.rule),QSignalBlocker(self.bo1),QSignalBlocker(self.top),QSignalBlocker(self.wins),QSignalBlocker(self.losses),QSignalBlocker(self.qualification):
            self.rule.setCurrentIndex(self.rule.findData(defaults.get('rule','knockout')))
            self.bo1.setChecked(defaults.get('bo1',qual))
            self.top.setValue(defaults.get('top',8))
            self.wins.setValue(defaults.get('wins',2))
            self.losses.setValue(defaults.get('losses',2))
            self.qualification.setChecked(defaults.get('qualification',qual))
        self._deciding_selection=defaults.get('decisive')
        self.refresh()

    def rule_changed(self,*_):
        self._deciding_selection=None
        self.update_stage_preview()

    def deciding_changed(self):
        self._deciding_selection=[item.data(Qt.ItemDataRole.UserRole) for item in self.deciding.selectedItems()]
        self.update_stage_preview()

    def update_stage_preview(self,*_):
        rule=self.rule.currentData()
        self.result_form.setRowVisible(self.top,rule=='top')
        self.result_form.setRowVisible(self.thresholds,rule=='threshold')
        self.deciding_label.setVisible(rule=='decisive')
        self.deciding.setVisible(rule=='decisive')
        try:
            p=self.store.stage_result_preview(self.tid,self.stage,rule=rule,bo1=self.bo1.isChecked(),
                top=self.top.value(),wins=self.wins.value(),losses=self.losses.value(),
                decisive=self._deciding_selection,qualification=self.qualification.isChecked())
        except (ValueError,SqliteError) as error:
            self.preview=None;self.stage_apply.setEnabled(False);self.forget_id.hide();self.stage_notice.setText(str(error));return
        self.preview=p
        if rule=='decisive':
            selected=p['settings']['decisive']
            with QSignalBlocker(self.deciding):
                self.deciding.clear()
                for e in p['encounters']:
                    a,b,w=(self.teams[i]['name'] for i in (e['a'],e['b'],e['winner']))
                    text=f"{a} — {b} · {w}"
                    if e['technical']:text+=' · '+self.t('Техническая победа')
                    else:text+=' · '+e['key'][2:]
                    item=QListWidgetItem(text);item.setData(Qt.ItemDataRole.UserRole,e['key'])
                    self.deciding.addItem(item);item.setSelected(e['key'] in selected)
        fill(self.stage_table,[(r['team_id'],(r['name'],r['wins'],r['losses'],r['tech_wins'],
            r['tech_losses'],self.t(OUTCOME_CAPTIONS[r['outcome']]))) for r in p['rows']])
        advanced=sum(r['outcome']=='advanced' for r in p['rows'])
        eliminated=sum(r['outcome']=='eliminated' for r in p['rows'])
        lines=[self.t('Проходят: {advanced} · выбывают: {eliminated} · встреч: {games}').format(
            advanced=advanced,eliminated=eliminated,games=len(p['encounters']))]
        if p['unplayed'] and self.qualification.isChecked():
            lines.append(self.t('Без встреч в этом этапе: {count} · их статусы не изменятся.').format(count=p['unplayed']))
        by_kind={'match':[],'queue':[],'series':[],'ungrouped':[]}
        for kind,key in p['blockers']:by_kind[kind].append(key)
        for kind,caption in (
            ('queue','Ожидают данных (введённые Match ID): {ids}'),
            ('match','Проверьте незавершённые/несопоставленные матчи: {ids}'),
            ('series','Проверьте незавершённые/спорные серии: {ids}'),
            ('ungrouped','Несгруппированные карты: {ids}')):
            ids=by_kind[kind]
            if ids:lines.append(self.t(caption).format(ids=', '.join(ids[:8])+('…' if len(ids)>8 else '')))
        self.forget_id.setVisible(bool(by_kind['queue']))
        lines.extend(self.t(REASON_CAPTIONS[r]) for r in p['reasons'])
        if self.saved:
            lines.append(self.t('Итоги этапа сохранены.') if p==self.saved else self.t('Данные или правило изменились после сохранения; проверьте новый итог.'))
        self.stage_notice.setText('\n'.join(lines))
        self.stage_apply.setEnabled(not p['blockers'] and not p['reasons'] and p!=self.saved)

    def forget_pending_id(self):
        ids=[key for kind,key in self.preview['blockers'] if kind=='queue'] if self.preview else []
        if not ids:return
        title=self.t('Исключить ошибочный Match ID…')
        if len(ids)==1:
            ident=ids[0]
        else:
            ident,ok=QInputDialog.getItem(self,title,self.t('Выберите ошибочно введённый ID'),ids,0,False)
            if not ok:return
        if QMessageBox.question(self,title,self.t(
                'Исключить {match} из ожидающих данных? Сохранённые матчи и статистика останутся без изменений.'
                ).format(match=ident),QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No)!=QMessageBox.StandardButton.Yes:return
        try:
            if self.exclude_queue_id is not None:
                self.exclude_queue_id(self.tid,self.stage,ident)
            else:
                self.store.forget_uncollected_intake(self.tid,self.stage,ident)
        except (ValueError,OSError,SqliteError) as error:
            self.update_stage_preview()
            self.stage_notice.setText(str(error)+'\n'+self.stage_notice.text());return
        self.changed=True
        self.refresh()

    def confirm_stage(self):
        if not self.preview:return
        try:self.saved=self.store.confirm_stage_result(self.tid,self.preview)
        except (ValueError,SqliteError) as error:
            self.update_stage_preview();self.stage_notice.setText(str(error)+'\n'+self.stage_notice.text());return
        self.changed=True
        self.refresh()

    def refresh(self):
        # A newly saved series may introduce another stage.
        with QSignalBlocker(self.stage_selector):
            for value in self.store.journal_stages(self.tid):
                if self.stage_selector.findData(value)<0:
                    self.stage_selector.addItem(value or self.t('Без этапа'),value)
        self.teams={r['id']:r for r in self.store.team_statuses(self.tid)}
        self.series=[r for r in self.store.tournament_series(self.tid) if r['season']==self.stage]
        self.groups=[r for r in self.store.series_suggestions(self.tid) if r['season']==self.stage]
        names=lambda r:' — '.join(self.teams.get(r[k],{}).get('name','—') for k in ('team_a_id','team_b_id'))
        fill(self.series_table,[(r['id'],(r['title'] or f"#{r['id']}",r['season'],names(r),
                 'BO'+str(r['best_of']) if r['best_of'] else '—',f"{r['score_a']}:{r['score_b']}",
                 self.t(SERIES_CAPTIONS[r['status']]),self.teams.get(r['winner_team_id'],{}).get('name',self.t('Ничья') if r['status']=='finished' else '—'),' '.join(r['match_ids']))) for r in self.series])
        fill(self.suggestions,[(i,(r['season'],names(r),len(r['match_ids']),' '.join(r['match_ids']))) for i,r in enumerate(self.groups)])
        count=sum(r['status'] in ('qualified','main') for r in self.teams.values())
        self.team_count.setText(self.t('Прошедших команд: {count} из {total}').format(count=count,total=len(self.teams)))
        self.saved=self.store.saved_stage_result(self.tid,self.stage)
        self.filter_teams()
        self.update_stage_preview()

    def filter_teams(self,*_):
        query=self.search.text().casefold()
        stage_outcomes={r['team_id']:r['outcome'] for r in self.saved['rows']} if self.saved else {}
        fill(self.team_table,[(t['id'],(t['name'],self.t(TEAM_CAPTIONS[t['status']]),
                              self.t(OUTCOME_CAPTIONS[stage_outcomes[t['id']]]) if t['id'] in stage_outcomes else '—')) for t in self.teams.values()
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
