"""Operator workspaces for the participant directory, match calendar and quick setup."""
from base64 import b64decode
from datetime import datetime
from pathlib import Path
from sqlite3 import Error as SqliteError

from .hud_switch import HudElementSwitch
from PySide6.QtCore import QDateTime, QLocale, Qt, Signal, QSignalBlocker, QSize
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView, QBoxLayout, QCheckBox, QComboBox, QDateTimeEdit, QDialog, QDialogButtonBox,
    QFileDialog, QFormLayout, QGridLayout, QGroupBox, QHBoxLayout, QHeaderView,
    QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QPushButton,
    QScrollArea, QSpinBox, QStackedWidget, QTableWidget, QTableWidgetItem,
    QTabWidget, QVBoxLayout, QWidget, QWizard, QWizardPage,
)

from .broadcast_competition import (CompetitionCalendar, resolve_series, series_maps, standings, configure_plan, configure_swiss,
                                    swiss_standings, swiss_candidates, new_series, direct, _plan)
from .broadcast_directory import BroadcastDirectory
from .catalog_excel import HEADERS, load_excel, save_excel, load_round_pairs, load_tournament_setup
from .tournament_panel import read_team_logo
from .tournaments import LOGO_PREFIX, validate_team_logo, _account
from .i18n_qt import ui_text, USER_TEXT_ROLE


def primary(text, callback):
    button=QPushButton(text)
    button.setObjectName('primary')
    button.clicked.connect(callback)
    return button


def action(text, callback):
    button=QPushButton(text)
    button.clicked.connect(callback)
    return button


def muted(text=''):
    label=QLabel(text)
    label.setObjectName('subtle')
    label.setWordWrap(True)
    return label


def select_rows(combo, rows, selected=None, placeholder=None):
    with QSignalBlocker(combo):
        combo.clear()
        if placeholder is not None:combo.addItem(placeholder,None)
        for ident, name in rows:
            combo.addItem(name,ident)
            combo.setItemData(combo.count()-1,True,USER_TEXT_ROLE)
        combo.setCurrentIndex(max(0,combo.findData(selected)))


def logo_image(value, size=42):
    pixmap=QPixmap()
    if value:
        pixmap.loadFromData(b64decode(value[len(LOGO_PREFIX):]),'PNG')
        if pixmap.isNull():return pixmap
        pixmap=pixmap.scaled(max(1,size-8),max(1,size-8),Qt.AspectRatioMode.KeepAspectRatio,Qt.TransformationMode.SmoothTransformation)
        sample=pixmap.toImage().scaled(16,16,Qt.AspectRatioMode.KeepAspectRatio,Qt.TransformationMode.SmoothTransformation)
        luminance=weight=0.0
        for y in range(sample.height()):
            for x in range(sample.width()):
                c=sample.pixelColor(x,y);a=c.alphaF()
                luminance+=a*(.2126*c.redF()+.7152*c.greenF()+.0722*c.blueF());weight+=a
        tile=QPixmap(size,size);tile.fill(Qt.GlobalColor.transparent)
        painter=QPainter(tile);painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor('#efe9d8' if weight and luminance/weight<.48 else '#252927'))
        painter.drawRoundedRect(0,0,size,size,5,5)
        painter.drawPixmap((size-pixmap.width())//2,(size-pixmap.height())//2,pixmap);painter.end()
        pixmap=tile
    return pixmap


def table(headers, *, minimum=350, stretch=1, sortable=True):
    view=QTableWidget(0,len(headers))
    view.setObjectName('directoryTable')
    view.setHorizontalHeaderLabels(headers)
    view.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    view.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    view.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    view.verticalHeader().hide()
    view.verticalHeader().setDefaultSectionSize(52)
    view.setAlternatingRowColors(True)
    view.setShowGrid(False)
    view.setMinimumHeight(minimum)
    view.setIconSize(QSize(38,38))
    view.setProperty('sortable',sortable)
    header=view.horizontalHeader()
    header.setMinimumHeight(38)
    header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
    header.setSortIndicator(max(0,stretch),Qt.SortOrder.AscendingOrder)
    if 0<=stretch<len(headers):header.setSectionResizeMode(stretch,QHeaderView.ResizeMode.Stretch)
    return view


def selected_ids(view):
    return [view.item(i.row(),0).data(Qt.ItemDataRole.UserRole)
            for i in view.selectionModel().selectedRows() if view.item(i.row(),0) is not None]

def fill_table(view, rows):
    """Keep rows and multi-selection stable; skip rebuilding unchanged catalogs."""
    if getattr(view,'_desk_rows',None)==rows:return
    view._desk_rows=rows
    selections=set(selected_ids(view))
    view.setSortingEnabled(False)
    view.setUpdatesEnabled(False)
    try:
        view.clearSelection()
        view.setRowCount(len(rows))
        for i,(ident,values,picture) in enumerate(rows):
            for j,value in enumerate(values):
                item=QTableWidgetItem(str(value if value is not None else '—'))
                item.setData(Qt.ItemDataRole.UserRole,ident)
                item.setData(USER_TEXT_ROLE,True)
                if j==0 and picture:item.setIcon(QIcon(logo_image(picture)))
                view.setItem(i,j,item)
        if selections:
            from PySide6.QtCore import QItemSelectionModel
            for i in range(view.rowCount()):
                if view.item(i,0).data(Qt.ItemDataRole.UserRole) in selections:
                    view.selectionModel().select(view.model().index(i,0),QItemSelectionModel.SelectionFlag.Select|QItemSelectionModel.SelectionFlag.Rows)
    finally:
        view.setSortingEnabled(bool(view.property('sortable')))
        view.setUpdatesEnabled(True)


def selected_id(view):
    item=view.currentItem()
    return item.data(Qt.ItemDataRole.UserRole) if item else None


def message(parent, operation, refresh=None):
    try:
        result=operation()
    except (ValueError,OSError,RuntimeError) as error:
        QMessageBox.warning(parent,ui_text(parent,'Ошибка'),str(error))
        return None
    if refresh:refresh()
    return result


class ImageField(QWidget):
    def __init__(self, value=None, parent=None):
        super().__init__(parent)
        self.value=value
        layout=QHBoxLayout(self);layout.setContentsMargins(0,0,0,0)
        self.preview=QLabel();self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setFixedSize(78,78);self.preview.setObjectName('imageWell')
        layout.addWidget(self.preview)
        buttons=QVBoxLayout()
        buttons.addWidget(action('Загрузить изображение…',self.choose))
        buttons.addWidget(action('Убрать изображение',self.clear))
        layout.addLayout(buttons,1)
        self.refresh()
    def refresh(self):
        self.preview.setPixmap(logo_image(self.value,68))
        if not self.value:self.preview.setText('—')
    def choose(self):
        path,_=QFileDialog.getOpenFileName(self,'Изображение','','Изображения (*.png *.jpg *.jpeg *.webp)')
        if path:
            try:self.value=read_team_logo(path)
            except (OSError,ValueError) as error:
                QMessageBox.warning(self,'Изображение',str(error));return
            self.refresh()
    def clear(self):
        self.value=None;self.refresh()


class CountryField(QComboBox):
    def __init__(self,value=''):
        super().__init__()
        self.setEditable(True);self.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.addItem('—','')
        codes={}
        for territory in QLocale.Country:
            code=QLocale.territoryToCode(territory)
            if len(code)==2 and code.isalpha():codes[code]=QLocale.territoryToString(territory)
        for code,title in sorted(codes.items()):
            self.addItem(f'{code} · {title}',code)
            self.setItemData(self.count()-1,True,USER_TEXT_ROLE)
        if value:self.setCurrentIndex(max(0,self.findData(value)))
    def value(self):
        current=self.currentText().strip()
        if not current or current=='—':return ''
        return current.split(' · ',1)[0]


class ParticipantDialog(QDialog):
    def __init__(self,kind,directory,record=None,parent=None,*,team_id=None):
        super().__init__(parent)
        self.kind=kind;self.directory=directory;self.record=record or {};self.saved=None
        self.setWindowTitle(('Команда' if kind=='teams' else 'Игрок')+(' · Редактирование' if record else ' · Новая запись'))
        self.resize(540,510 if kind=='players' else 340)
        layout=QVBoxLayout(self)
        form=QFormLayout();form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        self.fields={}
        fields=([('name','Название команды'),('shortName','Краткое название'),('country','Страна (ISO)')]
                if kind=='teams' else [('nickname','Никнейм'),('firstName','Имя'),('lastName','Фамилия'),
                      ('country','Страна (ISO)'),('accountId','SteamID64 / Account ID')])
        for key,title in fields:
            value=self.record.get(key)
            if key=='accountId' and value:value=str(76561197960265728+int(value))
            if key=='country':editor=CountryField(str(value or ''))
            else:
                editor=QLineEdit(str(value or ''));editor.setClearButtonEnabled(True)
                if key=='accountId' and value:editor.setReadOnly(True)
            self.fields[key]=editor
            form.addRow(title,editor)
        if kind=='players':
            self.team=QComboBox()
            select_rows(self.team,[(t['id'],t['name']) for t in directory.teams()],team_id or self.record.get('teamId'),'Без команды')
            form.addRow('Команда',self.team)
            self.role=QComboBox()
            for key,title in [('player','Игрок'),('reserve','Запасной'),('coach','Тренер'),('manager','Менеджер')]:self.role.addItem(title,key)
            self.role.setCurrentIndex(max(0,self.role.findData(self.record.get('role') or ('coach' if self.record.get('coach') else 'player'))))
            form.addRow('Роль',self.role)
        self.picture=ImageField(self.record.get('logo' if kind=='teams' else 'photo'),self)
        form.addRow('Логотип' if kind=='teams' else 'Фото',self.picture)
        layout.addLayout(form);layout.addStretch()
        self.error=muted();self.error.setObjectName('formError');layout.addWidget(self.error)
        buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Save|QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Save).setObjectName('primary')
        buttons.button(QDialogButtonBox.StandardButton.Save).setText('Сохранить')
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText('Отмена')
        buttons.accepted.connect(self.commit);buttons.rejected.connect(self.reject);layout.addWidget(buttons)
    def commit(self):
        values={key:editor.value() if isinstance(editor,CountryField) else editor.text() for key,editor in self.fields.items()}
        try:
            if self.kind=='teams':
                self.saved=self.directory.save_team({**values,'logo':self.picture.value},self.record.get('id'))
            else:
                self.saved=self.directory.save_player({**values,'photo':self.picture.value,
                    'teamId':self.team.currentData(),'role':self.role.currentData()},self.record.get('id'))
        except (ValueError,OSError) as error:self.error.setText(str(error));return
        self.accept()


class CatalogPage(QWidget):
    changed=Signal()
    def __init__(self,desk,kind):
        super().__init__()
        self.desk,self.kind=desk,kind
        layout=QVBoxLayout(self);layout.setContentsMargins(0,0,0,0);layout.setSpacing(15)
        top=QHBoxLayout()
        self.search=QLineEdit(placeholderText='Поиск по нику, имени, команде или Steam ID' if kind=='players' else 'Поиск по названию или стране')
        self.search.setClearButtonEnabled(True);self.search.textChanged.connect(self.refresh)
        top.addWidget(self.search,1)
        self.archive_filter=HudElementSwitch('Архивные');self.archive_filter.toggled.connect(self.refresh);top.addWidget(self.archive_filter)
        layout.addLayout(top)
        headers=['Логотип','Название команды','Краткое название','Страна','Игроки'] if kind=='teams' else ['Фото','Никнейм','Имя и фамилия','Команда','Страна','SteamID64','Роль']
        self.view=table(headers,stretch=1);self.view.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection);self.view.cellDoubleClicked.connect(lambda *_:self.edit())
        self.view.itemSelectionChanged.connect(self._update_selection_actions)
        layout.addWidget(self.view,1)
        footer=QVBoxLayout();footer.setSpacing(5)
        self.footer=footer
        status=QHBoxLayout()
        self.count=muted();status.addWidget(self.count,1)
        self.selection_hint=muted('Ctrl / Shift — выбрать несколько');status.addWidget(self.selection_hint)
        footer.addLayout(status)
        self.footer_actions=QGridLayout();self.footer_actions.setSpacing(6)
        self.archive_button=action('Удалить выбранные',self.archive)
        self.edit_button=action('Редактировать',self.edit)
        self.export_button=action('Экспорт Excel…',self.export_excel)
        self.import_button=action('Импорт Excel…',self.import_excel)
        self.add_button=primary('Добавить команду' if kind=='teams' else 'Добавить игрока',self.add)
        self._action_buttons=(self.archive_button,self.edit_button,self.export_button,self.import_button,self.add_button)
        self._action_columns=0
        footer.addLayout(self.footer_actions);layout.addLayout(footer)
        self.set_workspace_width(440)
        self.refresh()
    def set_workspace_width(self,width):
        # Calculate from actual font/style metrics; Windows may use larger
        # translated labels than Linux. Keep the status separate from actions.
        minimums=[max(b.sizeHint().width(),b.minimumSizeHint().width()) for b in self._action_buttons]
        columns=1
        for candidate in range(len(minimums),1,-1):
            required=sum(max(minimums[i::candidate]) for i in range(candidate))+6*(candidate-1)
            if required<=width-70:
                columns=candidate;break
        if columns==self._action_columns:return
        self._action_columns=columns
        for button in self._action_buttons:self.footer_actions.removeWidget(button)
        for i,button in enumerate(self._action_buttons):self.footer_actions.addWidget(button,i//columns,i%columns)


    def refresh(self,*_):
        data=self.desk.directory.snapshot()
        names={r['id']:r['name'] for r in data['teams']}
        from collections import Counter
        counts=Counter(p['teamId'] for p in data['players'] if not p.get('archived') and not p['coach'])
        query=self.search.text().casefold().strip()
        rows=[]
        for r in data[self.kind]:
            if bool(r.get('archived')) != self.archive_filter.isChecked():continue
            if self.kind=='teams':
                values=['—' if not r.get('logo') else '',r['name'],r['shortName'],r['country'],counts[r['id']]]
                picture=r.get('logo')
            else:
                values=['—' if not r.get('photo') else '',r['nickname'],' '.join(filter(None,[r['firstName'],r['lastName']])),names.get(r['teamId'],'—'),r['country'],
                        str(76561197960265728+r['accountId']) if r['accountId'] else '—',{'reserve':'Запасной','coach':'Тренер','manager':'Менеджер'}.get(r.get('role') or ('coach' if r['coach'] else 'player'),'Игрок')]
                picture=r.get('photo')
            if not query or query in ' '.join(map(str,values)).casefold() or query==str(r.get('accountId')):rows.append((r['id'],values,picture))
        fill_table(self.view,rows)
        self.count.setText(str(len(rows))+' · '+('команд' if self.kind=='teams' else 'игроков') if rows else ('Добавьте команду или импортируйте Excel' if self.kind=='teams' else 'Добавьте игрока или импортируйте Excel'))
        enabled=self.desk.can_edit()
        for button in (self.add_button,self.edit_button,self.import_button,self.archive_button):button.setEnabled(enabled)
        self.archive_button.setVisible(not self.archive_filter.isChecked())
        self._update_selection_actions()
    def _update_selection_actions(self):
        if not hasattr(self,'archive_button'):return
        n=len(selected_ids(self.view));editable=self.desk.can_edit()
        self.edit_button.setEnabled(editable and n==1)
        self.archive_button.setEnabled(editable and n>0 and not self.archive_filter.isChecked())
        self.selection_hint.setText(f'Выбрано: {n}' if n else 'Ctrl / Shift — выбрать несколько')
    def add(self):
        self._dialog(None)
    def edit(self):
        ident=selected_id(self.view)
        if ident:
            row=next((r for r in self.desk.directory.snapshot()[self.kind] if r['id']==ident),None)
            if row:self._dialog(row)
    def _dialog(self,row):
        if not self.desk.can_edit():return
        dialog=ParticipantDialog(self.kind,self.desk.directory,row,self)
        if dialog.exec()==QDialog.DialogCode.Accepted:self.changed.emit()
    def archive(self):
        ids=selected_ids(self.view)
        if ids and self.desk.can_edit():
            hint=f'Удалить из активного каталога выбранные записи ({len(ids)})? История матчей и архив сохранятся.'
            if self.kind=='teams':hint+=' Игроки останутся в каталоге без этой команды.'
            if QMessageBox.question(self,'Удалить выбранные',hint)==QMessageBox.StandardButton.Yes:
                message(self,lambda:self.desk.directory.archive_many(self.kind,ids),self.changed.emit)
    def export_excel(self,template=False):
        path,_=QFileDialog.getSaveFileName(self,'Экспорт Excel',self.kind+'.xlsx','Excel (*.xlsx)')
        if path:message(self,lambda:save_excel(path,self.kind,None if template else self.desk.directory))
    def import_excel(self):
        if not self.desk.can_edit():return
        dialog=QDialog(self);dialog.setWindowTitle('Импорт Excel');dialog.resize(680,370)
        layout=QVBoxLayout(dialog)
        layout.addWidget(muted('Скачайте шаблон, заполните таблицу и выберите файл. Существующие записи сопоставляются по названию команды или Steam ID.'))
        sample=table([label for label,_ in HEADERS[self.kind]],minimum=100,stretch=0)
        sample.setRowCount(1);layout.addWidget(sample,1)
        buttons=QHBoxLayout();buttons.addWidget(action('Скачать шаблон',lambda:self.export_excel(True)))
        chosen=QLineEdit();chosen.setReadOnly(True)
        rows=[]
        def choose():
            path,_=QFileDialog.getOpenFileName(dialog,'Excel','','Excel (*.xlsx)')
            if not path:return
            try:
                imported=load_excel(path,self.kind)
            except Exception as error:QMessageBox.warning(dialog,'Импорт',str(error));return
            rows[:]=imported;chosen.setText(Path(path).name)
            sample.setRowCount(min(8,len(imported)))
            for i,row in enumerate(imported[:8]):
                for j,(_,key) in enumerate(HEADERS[self.kind]):sample.setItem(i,j,QTableWidgetItem(('✓' if row.get(key) else '—') if key in ('logo','photo') else str(row.get(key,''))))
            confirm.setEnabled(True)
        buttons.addWidget(chosen,1);buttons.addWidget(action('Выбрать файл…',choose));layout.addLayout(buttons)
        bar=QHBoxLayout();bar.addStretch();bar.addWidget(action('Отмена',dialog.reject))
        def apply():
            try:self.desk.directory.import_rows(self.kind,rows)
            except (ValueError,OSError) as error:QMessageBox.warning(dialog,'Импорт',str(error));return
            dialog.accept()
        confirm=primary('Импортировать',apply);confirm.setEnabled(False);bar.addWidget(confirm);layout.addLayout(bar)
        if dialog.exec()==QDialog.DialogCode.Accepted:self.changed.emit()


class TournamentDialog(QDialog):
    """Choose directory participants and configure a new competition in one form."""
    def __init__(self,desk,parent=None,*,existing=None):
        super().__init__(parent)
        self.desk=desk;self.ident=None;self.existing=existing
        self.setWindowTitle('Настройки турнира' if existing else 'Создать турнир');self.resize(790,650)
        layout=QVBoxLayout(self)
        form=QFormLayout()
        self.name=QLineEdit((existing or {}).get('name',''));form.addRow('Название турнира',self.name)
        self.logo=ImageField((existing or {}).get('logo'),self);form.addRow('Логотип турнира',self.logo)
        self.mode=QComboBox();self.mode.addItem('Плей-офф','playoff');self.mode.addItem('Группы + плей-офф','groups');self.mode.addItem('Swiss + плей-офф','swiss')
        form.addRow('Структура турнира',self.mode)
        self.bracket=QComboBox();self.bracket.addItem('Single Elimination','single');self.bracket.addItem('Double Elimination','double')
        form.addRow('Сетка',self.bracket)
        self.playoff_bo=QComboBox()
        for n in (1,3,5,7,9):self.playoff_bo.addItem('BO'+str(n),n)
        self.playoff_bo.setCurrentIndex(1);form.addRow('BO плей-офф',self.playoff_bo)
        self.group_bo=QComboBox()
        for n in range(1,10):self.group_bo.addItem('BO'+str(n),n)
        self.advance=QSpinBox();self.advance.setRange(1,64);self.advance.setValue(2)
        self.group_count=QSpinBox();self.group_count.setRange(1,12);self.group_count.setValue(2)
        for title,field in [('BO групп',self.group_bo),('Количество групп',self.group_count),('Выходят из группы',self.advance)]:form.addRow(title,field)
        self.swiss_bo=QComboBox()
        for n in (1,3,5,7,9):self.swiss_bo.addItem('BO'+str(n),n)
        self.qualify,self.eliminate=QSpinBox(),QSpinBox()
        for box in (self.qualify,self.eliminate):box.setRange(1,9);box.setValue(3)
        for title,field in [('BO Swiss',self.swiss_bo),('Побед для выхода',self.qualify),('Поражений для вылета',self.eliminate)]:form.addRow(title,field)
        self.form=form
        self.points={}
        point_row=QHBoxLayout()
        for key,label,value in [('win','Победа',3),('draw','Ничья',1),('loss','Поражение',0)]:
            field=QSpinBox();field.setRange(-1000,1000);field.setValue((existing or {}).get('seriesPoints',{}).get(key,value));self.points[key]=field
            point_row.addWidget(QLabel(label));point_row.addWidget(field)
        form.addRow('Очки за серию',point_row)
        layout.addLayout(form)
        self.teams=table(['','Команда','Группа'],minimum=180,stretch=1)
        self.teams.setSortingEnabled(False)
        profiles=desk.directory.teams()
        self.teams.setRowCount(len(profiles))
        self.entries=[]
        enrolled=set(desk.directory.tournament_members(existing['id'])) if existing else set()
        for i,t in enumerate(profiles):
            checkbox=QCheckBox();checkbox.setChecked(t['id'] in enrolled);self.teams.setCellWidget(i,0,checkbox)
            item=QTableWidgetItem(t['name']);item.setIcon(QIcon(logo_image(t.get('logo'))));self.teams.setItem(i,1,item)
            group=QComboBox();self.teams.setCellWidget(i,2,group);self.entries.append((t['id'],checkbox,group))
        layout.addWidget(QLabel('Участники'));layout.addWidget(self.teams,1)
        self.mode.currentIndexChanged.connect(self.update_groups);self.group_count.valueChanged.connect(self.update_groups)
        self.update_groups()
        self.error=muted();self.error.setObjectName('formError');layout.addWidget(self.error)
        foot=QHBoxLayout();foot.addStretch();foot.addWidget(action('Отмена',self.reject));foot.addWidget(primary('Сохранить' if existing else 'Создать турнир',self.commit));layout.addLayout(foot)
    def update_groups(self,*_):
        grouped=self.mode.currentData()=='groups'
        swiss=self.mode.currentData()=='swiss'
        for field in (self.group_bo,self.advance,self.group_count):self.form.setRowVisible(field,grouped)
        for field in (self.swiss_bo,self.qualify,self.eliminate):self.form.setRowVisible(field,swiss)
        self.teams.setColumnHidden(2,not grouped)
        for i,(_,_,group) in enumerate(self.entries):
            current=group.currentData()
            select_rows(group,[(i,chr(65+i)) for i in range(self.group_count.value())],current if current is not None else i%self.group_count.value())
    def commit(self):
        teams=[id for id,check,_ in self.entries if check.isChecked()]
        groups={}
        if self.mode.currentData()=='groups':
            for ident,check,group in self.entries:
                if check.isChecked():groups.setdefault(group.currentData(),[]).append(ident)
        try:
            name=self.name.text().strip()
            if not name:raise ValueError('Укажите название турнира.')
            if len(teams)<2:raise ValueError('Выберите минимум две команды.')
            if groups and (len(groups)!=self.group_count.value() or any(len(g)<max(2,self.advance.value()) for g in groups.values()) or len(groups)*self.advance.value()<2):
                raise ValueError('Распределите команды по всем группам. Проверьте количество выходящих.')
            self.ident=self.desk.create_tournament(name,teams,groups,
                self.group_bo.currentData(),self.advance.value(),self.bracket.currentData(),self.playoff_bo.currentData(),
                {key:field.value() for key,field in self.points.items()},self.logo.value,existing=self.existing,
                swiss={'best_of':self.swiss_bo.currentData(),'qualify':self.qualify.value(),'eliminate':self.eliminate.value()} if self.mode.currentData()=='swiss' else None)
        except (ValueError,OSError) as error:self.error.setText(str(error));return
        self.accept()


class TournamentPage(QWidget):
    def __init__(self,desk):
        super().__init__();self.desk=desk
        layout=QVBoxLayout(self);layout.setContentsMargins(0,0,0,0);layout.setSpacing(12)
        top=QBoxLayout(QBoxLayout.Direction.LeftToRight);self.top_row=top
        self.search=QLineEdit(placeholderText='Поиск турнира');self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.refresh);top.addWidget(self.search,1)
        self.import_setup=action('Импорт турнира Excel…',self.import_tournament)
        top.addWidget(self.import_setup)
        self.delete_button=action('Удалить турнир…',self.delete_selected);top.addWidget(self.delete_button)
        self.create=primary('Создать турнир',self.create_tournament);top.addWidget(self.create);layout.addLayout(top)
        self.view=table(['Логотип','Турнир','Команды','Матчи','Формат'],minimum=90,stretch=1)
        self.view.itemSelectionChanged.connect(self.details)
        self.view.cellDoubleClicked.connect(lambda *_:self.activate())
        layout.addWidget(self.view)
        buttons=QBoxLayout(QBoxLayout.Direction.LeftToRight);self.action_row=buttons;self.active=muted();buttons.addWidget(self.active,1)
        self.update_rosters=action('Обновить составы из каталога…',self.sync_rosters);buttons.addWidget(self.update_rosters)
        self.edit_button=action('Настройки турнира…',self.edit_tournament);buttons.addWidget(self.edit_button)
        self.activate_button=primary('Сделать активным',self.activate);buttons.addWidget(self.activate_button)
        layout.addLayout(buttons)
        self.tabs=QTabWidget();self.tabs.setObjectName('workspaceTabs')
        self.group_tab=QWidget();self.group_tab.setObjectName('scrollContent');self.group_layout=QVBoxLayout(self.group_tab);self.group_layout.setContentsMargins(4,10,4,4)
        self.playoff_tab=QWidget();self.playoff_tab.setObjectName('scrollContent');self.playoff_layout=QVBoxLayout(self.playoff_tab);self.playoff_layout.setContentsMargins(4,10,4,4)
        self.tabs.addTab(self.group_tab,'Группы');self.tabs.addTab(self.playoff_tab,'Плей-офф')
        layout.addWidget(self.tabs,1)
        self.refresh()
    def set_workspace_width(self,width):
        self._workspace_width=width
        direction=QBoxLayout.Direction.LeftToRight if width>=1100 else QBoxLayout.Direction.TopToBottom
        self.top_row.setDirection(direction);self.action_row.setDirection(direction)
        if getattr(self,'swiss_row',None) is not None:self.swiss_row.setDirection(direction)
    def refresh(self,*_):
        rows=[];query=self.search.text().strip().casefold()
        for tid,name in self.desk.manager.tournament_store.list():
            if query and query not in name.casefold():continue
            d=self.desk.manager.tournament_store.get(tid);p=d.get('competition',{})
            fmt=('Swiss · ' if p.get('swiss') else 'Группы · ' if p.get('groups') else '')+('Double Elimination' if p.get('format')=='double' else 'Single Elimination') if p.get('series') or p.get('swiss') else 'Свободный'
            rows.append((tid,['',name,sum(not t.get('archived') for t in d['teams']),len(d['matches']),fmt],d.get('logo')))
        with QSignalBlocker(self.view):fill_table(self.view,rows)
        self.view.setFixedHeight(min(190,max(100,44+52*len(rows))))
        if not selected_id(self.view):
            for i in range(self.view.rowCount()):
                if self.view.item(i,0).data(Qt.ItemDataRole.UserRole)==self.desk.active_tournament():
                    self.view.selectRow(i);break
        self.active.setText(ui_text(self,'Активный турнир: {name}',name=self.desk.manager.tournaments.tournament.currentText() or '—'))
        self.create.setEnabled(self.desk.can_edit());self.import_setup.setEnabled(self.desk.can_edit());self.details()
    def import_tournament(self):
        if not self.desk.can_edit():return
        filename,_=QFileDialog.getOpenFileName(self,'Импорт турнира','','Excel (*.xlsx)')
        if not filename:return
        try:structure,args=load_tournament_setup(filename)
        except Exception as error:QMessageBox.warning(self,'Импорт турнира',str(error));return
        setup,teams=args[:2]
        summary=f"{setup['name']} · {structure}\n{len(teams)} команд, {len(args[-1])} участников, {len(args[2])} серий. Импортировать?"
        if QMessageBox.question(self,'Импорт турнира',summary)!=QMessageBox.StandardButton.Yes:return
        importer=self.desk.directory.import_swiss_setup if structure=='Swiss' else self.desk.directory.import_group_setup
        try:tid=importer(*args)
        except (ValueError,OSError) as error:QMessageBox.warning(self,'Импорт турнира',str(error));return
        self.desk.set_tournament(tid);self.desk.refresh()

    def create_tournament(self):
        if not self.desk.can_edit():return
        dialog=TournamentDialog(self.desk,self)
        if dialog.exec()==QDialog.DialogCode.Accepted:
            self.desk.set_tournament(dialog.ident)
            self.desk.refresh()
    def activate(self):
        tid=selected_id(self.view)
        if tid and self.desk.can_edit():self.desk.set_tournament(tid);self.desk.refresh()
    def delete_selected(self):
        tid=selected_id(self.view)
        if not tid or not self.desk.can_edit():return
        data=self.desk.manager.tournament_store.get(tid)
        if not data:return
        question=ui_text(self,'Удалить турнир «{name}»? Его расписание и результаты исчезнут из HUD Manager. Команды и игроки в общем каталоге останутся. Перед удалением будет создана резервная копия базы.',name=data['name'])
        if QMessageBox.question(self,ui_text(self,'Удалить турнир'),question,
                                QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,
                                QMessageBox.StandardButton.No)!=QMessageBox.StandardButton.Yes:return
        try:
            backup=self.desk.manager.tournament_store.delete_tournament(tid,confirmed=True)
        except (ValueError,OSError,SqliteError) as error:
            QMessageBox.warning(self,ui_text(self,'Удалить турнир'),str(error));return
        if self.desk.active_tournament()==tid:
            self.desk.set_tournament('')
        else:
            self.desk.manager.tournaments._refresh_local()
        self.desk.refresh()
        QMessageBox.information(self,ui_text(self,'Турнир удалён'),
                                ui_text(self,'Резервная копия базы: {path}',path=str(backup)))

    def edit_tournament(self):
        tid=selected_id(self.view)
        if not tid or not self.desk.can_edit():return
        data=self.desk.manager.tournament_store.get(tid)
        plan=data.get('competition',{})
        if not plan.get('series') and not plan.get('swiss'):
            dialog=TournamentDialog(self.desk,self,existing=data)
            if dialog.exec()==QDialog.DialogCode.Accepted:self.desk.set_tournament(tid);self.desk.refresh()
            return
        dialog=QDialog(self);dialog.setWindowTitle('Настройки турнира');dialog.resize(500,300)
        layout=QVBoxLayout(dialog);form=QFormLayout();layout.addLayout(form)
        name=QLineEdit(data['name']);form.addRow('Название',name)
        logo=ImageField(data.get('logo'),dialog);form.addRow('Логотип',logo)
        points={}
        for key,label,value in [('win','Очки за победу',data.get('seriesPoints',{}).get('win',3)),('draw','Очки за ничью',plan.get('drawPoints',1)),('loss','Очки за поражение',data.get('seriesPoints',{}).get('loss',0))]:
            box=QSpinBox();box.setRange(-1000,1000);box.setValue(value);form.addRow(label,box);points[key]=box
        fmt=QComboBox();fmt.addItem('Single Elimination','single');fmt.addItem('Double Elimination','double')
        fmt.setCurrentIndex(fmt.findData(plan.get('format','single')))
        best=QComboBox()
        for n in (1,3,5,7,9):best.addItem('BO'+str(n),n)
        best.setCurrentIndex(best.findData(plan.get('playoffBestOf',3)))
        can_change=not any(row.get('bracket') for row in plan['series'])
        fmt.setEnabled(can_change);best.setEnabled(can_change)
        form.addRow('Сетка плей-офф',fmt);form.addRow('BO плей-офф',best)
        status=muted('Участники зафиксированы расписанием. Отдельные серии редактируются в календаре.')
        layout.addWidget(status)
        def commit():
            try:
                store=self.desk.manager.tournament_store
                with store._lock,store._db:
                    from .tournaments import _name,validate_tournament
                    current=store.get(tid);current['name']=_name(name.text())
                    if logo.value:current['logo']=validate_team_logo(logo.value)
                    else:current.pop('logo',None)
                    current['seriesPoints']={k:points[k].value() for k in ('win','loss')}
                    current['competition']['drawPoints']=points['draw'].value()
                    if can_change:current['competition'].update(format=fmt.currentData(),playoffBestOf=best.currentData())
                    validate_tournament(current);store._write(current)
            except (ValueError,OSError) as error:status.setText(str(error));return
            dialog.accept()
        row=QHBoxLayout();row.addStretch();row.addWidget(action('Отмена',dialog.reject));row.addWidget(primary('Сохранить',commit));layout.addLayout(row)
        if dialog.exec()==QDialog.DialogCode.Accepted:self.desk.refresh()
    def sync_rosters(self):
        tid=selected_id(self.view)
        if tid and self.desk.can_edit() and QMessageBox.question(self,'Обновить составы','Применить текущие регистрации из единого каталога? Сохранённые результаты и история переходов останутся.')==QMessageBox.StandardButton.Yes:
            message(self,lambda:self.desk.directory.assign(tid,self.desk.directory.tournament_members(tid)),self.desk.refresh)
    @staticmethod
    def clear(layout):
        while layout.count():
            item=layout.takeAt(0)
            widget=item.widget()
            if widget:
                widget.hide();widget.setParent(None);widget.deleteLater()
            elif item.layout():
                child=item.layout();TournamentPage.clear(child);child.deleteLater()
    def details(self,*_):
        self.clear(self.group_layout);self.clear(self.playoff_layout)
        self.swiss_row=None
        tid=selected_id(self.view)
        self.activate_button.setEnabled(bool(tid) and self.desk.can_edit())
        self.update_rosters.setEnabled(bool(tid) and self.desk.can_edit())
        self.edit_button.setEnabled(bool(tid) and self.desk.can_edit())
        self.delete_button.setEnabled(bool(tid) and self.desk.can_edit())
        data=self.desk.manager.tournament_store.get(tid)
        if not data:
            for l in (self.group_layout,self.playoff_layout):l.addWidget(muted('Выберите турнир для просмотра.'));l.addStretch()
            return
        names={t['id']:t['name'] for t in data['teams']}
        plan=data.get('competition',{})
        with QSignalBlocker(self.tabs):self.tabs.setTabText(0,'Swiss' if plan.get('swiss') else 'Группы')
        if plan.get('swiss'):
            self.swiss_details(data,tid)
        for group in plan.get('groups',[]):
            title=QLabel('Группа '+group['name']);title.setObjectName('subheading');self.group_layout.addWidget(title)
            view=table(['Место','Команда','Серии','В','Н','П','Карты','Очки'],minimum=100,stretch=1,sortable=False)
            standings_rows=standings(data,group)
            view.verticalHeader().setDefaultSectionSize(32)
            fill_table(view,[(row['teamId'],[i+1,row['name'],row['played'],row['wins'],row['draws'],row['losses'],
                f"{row['mapsFor']}:{row['mapsAgainst']}",row['points']],None) for i,row in enumerate(standings_rows)])
            view.setMinimumHeight(min(340,60+32*len(standings_rows)));self.group_layout.addWidget(view)
        if not plan.get('groups') and not plan.get('swiss'):self.group_layout.addWidget(muted('Групповой этап отсутствует.'))
        self.group_layout.addStretch()
        rows=[s for s in resolve_series(data) if s['bracket']]
        if not rows:
            self.playoff_layout.addWidget(muted('После завершения групповых серий сформируйте сетку плей-офф.'))
            if plan.get('groups') or plan.get('swiss'):
                control=primary('Сформировать плей-офф',lambda:message(self,lambda:self.desk.calendar.start_playoff(tid),self.desk.refresh))
                control.setEnabled(self.desk.can_edit());self.playoff_layout.addWidget(control)
        else:
            # Scrollable columns by round keep the actual dependency visible.
            scroll=QScrollArea();scroll.setWidgetResizable(True);frame=QWidget();flow=QHBoxLayout(frame);flow.setAlignment(Qt.AlignmentFlag.AlignLeft|Qt.AlignmentFlag.AlignTop)
            columns={}
            for s in rows:
                label=s['label'].split(' · ',1)[1] if s['label'].startswith('P') and ' · ' in s['label'] else s['label']
                if label not in columns:
                    group=QGroupBox(label);group.setMinimumWidth(208);col=QVBoxLayout(group);col.setAlignment(Qt.AlignmentFlag.AlignTop);columns[label]=col;flow.addWidget(group)
                left,right=[names.get(x,'Ожидание' if s['status']=='pending' else 'BYE') for x in s['teams']]
                button=QPushButton(f"{s['date'].replace('T',' ')[:16]}\n{left}  {s['total'][0]}\n{right}  {s['total'][1]}")
                button.setObjectName('seriesCard');button.clicked.connect(lambda _,i=s['id']:self.desk.series_dialog(tid,i))
                columns[label].addWidget(button)
            scroll.setWidget(frame);self.playoff_layout.addWidget(scroll)
        self.playoff_layout.addStretch()

    def swiss_details(self,data,tid):
        plan=data['competition'];config=plan['swiss']
        rows=swiss_standings(data);names={r['teamId']:r['name'] for r in rows}
        bar=QBoxLayout(QBoxLayout.Direction.LeftToRight if getattr(self,'_workspace_width',1200)>=1100 else QBoxLayout.Direction.TopToBottom);self.swiss_row=bar
        bar.addWidget(muted(f"{config['qualifyWins']} побед для выхода · {config['eliminateLosses']} поражений для вылета · {len(rows)} команд"),1)
        rounds=[s for s in resolve_series(data) if s.get('swissRound')]
        latest=max((s['swissRound'] for s in rounds),default=0)
        following=not rounds or all(s['done'] for s in rounds)
        add=primary(f'Пары раунда {latest+1}…',lambda:self.swiss_round_dialog(tid))
        add.setEnabled(self.desk.can_edit() and following and any(r['status']=='playing' for r in rows))
        bar.addWidget(add)
        if latest:
            edit=action('Изменить пары',lambda:self.swiss_round_dialog(tid,latest))
            edit.setEnabled(self.desk.can_edit() and not any(s['matches'] or sum(s['score']) or s['id']==plan.get('active') or s['id'] in plan['bindings'].values() for s in rounds if s['swissRound']==latest))
            bar.addWidget(edit)
        self.group_layout.addLayout(bar)
        scroll=QScrollArea();scroll.setWidgetResizable(True)
        frame=QWidget();frame.setObjectName('scrollContent');flow=QHBoxLayout(frame);flow.setAlignment(Qt.AlignmentFlag.AlignLeft|Qt.AlignmentFlag.AlignTop)
        for number in range(1,max(latest, config['qualifyWins']+config['eliminateLosses']-1)+1):
            column=QWidget();column.setMinimumWidth(172);content=QVBoxLayout(column);content.setContentsMargins(3,3,3,3);content.setSpacing(5)
            title=QLabel('Раунд '+str(number));title.setObjectName('subheading');content.addWidget(title)
            grouped={}
            for match in rounds:
                if match['swissRound']!=number:continue
                key=match['label'].rsplit(' · ',1)[-1]
                if key not in grouped:
                    group=QGroupBox(key);inside=QVBoxLayout(group);inside.setContentsMargins(6,6,6,6);inside.setSpacing(4);content.addWidget(group);grouped[key]=inside
                a,b=match['teams']
                card=QPushButton(f"S{match.get('swissMatchNo','')}  ·  {match['date'][11:16] or match['date'][:10] or '—'}\n{names.get(a,'BYE')}  {match['total'][0]}\n{names.get(b,'BYE')}  {match['total'][1]}")
                card.setObjectName('swissCard');card.clicked.connect(lambda _,ident=match['id']:self.desk.series_dialog(tid,ident))
                grouped[key].addWidget(card)
            if number>latest:
                for wins in range(config['qualifyWins']-1,-1,-1):
                    losses=number-1-wins
                    if 0<=losses<config['eliminateLosses']:
                        placeholder=QGroupBox(f'{wins}–{losses}')
                        inside=QVBoxLayout(placeholder);inside.setContentsMargins(6,6,6,6);inside.setSpacing(3)
                        slots=[slot for slot in plan.get('swissSlots',[]) if slot['round']==number and slot['wins']==wins and slot['losses']==losses]
                        for slot in slots:inside.addWidget(muted(f"S{slot['number']} · {slot['date'].replace('T',' ')[:16]}"))
                        if not slots:inside.addWidget(muted('Ожидает пар' if number==latest+1 else 'Ожидает результатов'))
                        content.addWidget(placeholder)
            content.addStretch();flow.addWidget(column)
        results=QWidget();results.setMinimumWidth(170);result_layout=QVBoxLayout(results);result_layout.setContentsMargins(3,3,3,3)
        for status,title in [('qualified','Прошли'),('playing','Продолжают'),('eliminated','Выбыли')]:
            participants=[r for r in rows if r['status']==status]
            group=QGroupBox(f'{title} · {len(participants)}');inside=QVBoxLayout(group)
            for r in participants:inside.addWidget(QLabel(f"{r['wins']}–{r['losses']}   {r['name']}"))
            result_layout.addWidget(group)
        result_layout.addStretch();flow.addWidget(results);scroll.setWidget(frame);scroll.setMinimumHeight(320)
        self.group_layout.addWidget(scroll,1)
    def swiss_round_dialog(self,tid,number=None):
        if not self.desk.can_edit():return
        try:dialog=SwissRoundDialog(self.desk,tid,number,self)
        except ValueError as error:QMessageBox.warning(self,'Swiss',str(error));return
        if dialog.exec()==QDialog.DialogCode.Accepted:self.desk.refresh()


class SwissRoundDialog(QDialog):
    def __init__(self,desk,tid,number=None,parent=None):
        super().__init__(parent);self.desk,self.tid,self.number=desk,tid,number
        data=desk.manager.tournament_store.get(tid)
        previous=[]
        if number:
            previous=[s for s in data['competition']['series'] if s.get('swissRound')==number]
            data['competition']['series']=[s for s in data['competition']['series'] if s.get('swissRound')!=number]
        self.round_no,self.candidates=swiss_candidates(data)
        if not self.candidates:raise ValueError('Все команды завершили Swiss.')
        self.setWindowTitle(f'Swiss · Раунд {self.round_no}');self.resize(790,620)
        layout=QVBoxLayout(self)
        layout.addWidget(muted('Составьте пары из команд с одинаковым результатом. Каждый участник должен быть выбран один раз. При нечётном числе участников назначьте BYE.'))
        self.table=table(['Пара','Команда A','Команда B','Дата'],minimum=300,stretch=1,sortable=False)
        count=(len(self.candidates)+1)//2;self.table.setRowCount(count)
        self.table.horizontalHeader().setSectionResizeMode(2,QHeaderView.ResizeMode.Stretch)
        self.fields=[]
        choices=[(r['teamId'],f"{r['wins']}–{r['losses']}   {r['name']}") for r in self.candidates]
        for i in range(count):
            self.table.setItem(i,0,QTableWidgetItem(str(i+1)));a,b=QComboBox(),QComboBox()
            pair=previous[i] if i<len(previous) else None
            for j,c in enumerate((a,b)):
                select_rows(c,choices,pair['slots'][j]['team'] if pair else None,'Выберите команду' if j==0 else 'BYE / не выбрана')
                self.table.setCellWidget(i,j+1,c)
            date=QLineEdit(pair['date'] if pair else '')
            date.setPlaceholderText('ГГГГ-ММ-ДДTЧЧ:ММ');date.setMaximumWidth(150);self.table.setCellWidget(i,3,date)
            self.fields.append((a,b,date))
        layout.addWidget(self.table,1)
        self.error=muted();self.error.setObjectName('formError');layout.addWidget(self.error)
        bar=QHBoxLayout();bar.addWidget(action('Импорт пар из Excel…',self.import_pairs));bar.addStretch();bar.addWidget(action('Отмена',self.reject));bar.addWidget(primary('Подтвердить пары',self.commit));layout.addLayout(bar)
    def import_pairs(self):
        filename,_=QFileDialog.getOpenFileName(self,'Импорт пар','','Excel (*.xlsx)')
        if not filename:return
        try:
            pairs,dates=load_round_pairs(filename,self.candidates)
            if len(pairs)!=len(self.fields):raise ValueError('Количество пар отличается от раунда.')
            for (left,right),date,(a,b,field) in zip(pairs,dates,self.fields):
                a.setCurrentIndex(a.findData(left));b.setCurrentIndex(b.findData(right));field.setText(date)
        except Exception as error:self.error.setText(str(error))
    def commit(self):
        pairs=[(a.currentData(),b.currentData()) for a,b,_ in self.fields]
        dates=[field.text().strip() for _,_,field in self.fields]
        try:
            if self.number:self.desk.calendar.replace_swiss_round(self.tid,self.number,pairs,dates)
            else:self.desk.calendar.add_swiss_round(self.tid,pairs,dates)
        except (ValueError,OSError) as error:self.error.setText(str(error));return
        self.accept()


STATUS={'scheduled':'Будущая','live':'Текущая','finished':'Завершена','pending':'Ожидание','bye':'BYE','cancelled':'Не требуется'}


class SeriesDialog(QDialog):
    def __init__(self,desk,tid,series=None,parent=None):
        super().__init__(parent);self.desk,self.tid,self.series=desk,tid,series
        self.setWindowTitle('Редактировать серию' if series else 'Создать серию')
        self.resize(600,330)
        data=desk.manager.tournament_store.get(tid)
        layout=QVBoxLayout(self);form=QFormLayout();layout.addLayout(form)
        self.label=QLineEdit(series.get('label','') if series else '');form.addRow('Название / этап',self.label)
        self.bo=QComboBox()
        for n in (1,2,3,5,7,9):self.bo.addItem('BO'+str(n),n)
        self.bo.setCurrentIndex(max(0,self.bo.findData(series.get('bestOf',1) if series else 1)))
        form.addRow('Формат',self.bo)
        self.date=QDateTimeEdit(QDateTime.currentDateTime());self.date.setDisplayFormat('dd.MM.yyyy HH:mm');self.date.setCalendarPopup(True)
        self.has_date=HudElementSwitch('Запланировать на дату');self.has_date.setChecked(bool(series and series['date']))
        if series and series['date']:
            dt=QDateTime.fromString(series['date'] if 'T' in series['date'] else series['date']+'T00:00:00',Qt.DateFormat.ISODate)
            if dt.isValid():self.date.setDateTime(dt)
        self.original_date=self.date.dateTime()
        self.date.setEnabled(self.has_date.isChecked());self.has_date.toggled.connect(self.date.setEnabled);form.addRow(self.has_date,self.date)
        names={t['id']:t['name'] for t in data['teams']}
        self.left,self.right=QComboBox(),QComboBox()
        rows=[(t['id'],t['name']) for t in data['teams'] if not t.get('archived')]
        for side in (self.left,self.right):select_rows(side,rows,None,'Выберите команду')
        if series:
            resolved=series['teams']
            for i,c in enumerate((self.left,self.right)):
                select_rows(c,list(names.items()),resolved[i],'Ожидание')
                c.setEnabled(not series['group'] and not series['bracket'] and not series.get('swissRound') and not series['matches'] and not sum(series['score']) and series['status']=='scheduled')
        for label,c in [('Янтарные',self.left),('Сапфировые',self.right)]:form.addRow(label,c)
        self.a,self.b=QSpinBox(),QSpinBox()
        score=QHBoxLayout()
        for i,c in enumerate((self.a,self.b)):
            c.setRange(0,9);c.setValue(series['score'][i] if series else 0);score.addWidget(c)
            if i==0:score.addWidget(QLabel(' : '))
        self.map_boxes={}
        if series:
            form.addRow('Счёт серии' if series['matches'] else 'Счёт вручную',score)
            if series['matches']:
                for c in (self.a,self.b,self.bo):c.setEnabled(False)
                games=series_maps(series,{m['id']:m for m in data['matches']},resolved)
                for i,mid in enumerate(series['matches'],1):
                    box=QComboBox()
                    if mid in games:
                        automatic=games[mid][0]
                        box.addItem(ui_text(self,'Авто')+' · '+names[automatic],None)
                        for team in resolved:
                            box.addItem(names[team],team)
                        box.setCurrentIndex(max(0,box.findData(series.get('winnerOverrides',{}).get(mid))))
                        self.map_boxes[mid]=box,automatic
                        box.currentIndexChanged.connect(self.update_score)
                    else:
                        box.addItem('—')
                        box.setEnabled(False)
                    form.addRow(ui_text(self,'Карта')+f' {i} · {mid}',box)
                self.update_score()
        self.error=muted();self.error.setObjectName('formError');layout.addWidget(self.error)
        bar=QHBoxLayout();bar.addStretch();bar.addWidget(action('Отмена',self.reject));bar.addWidget(primary('Сохранить',self.commit));layout.addLayout(bar)
    def update_score(self):
        score=list(self.series['score'])
        for mid,(box,automatic) in self.map_boxes.items():
            if mid in self.series.get('mapWinners',{}):
                score[self.series['teams'].index(automatic)]-=1
            score[self.series['teams'].index(box.currentData() or automatic)]+=1
        self.a.setValue(score[0])
        self.b.setValue(score[1])

    def commit(self):
        date=self.date.dateTime().toString(Qt.DateFormat.ISODate) if self.has_date.isChecked() else ''
        if self.series and date and self.date.dateTime()==self.original_date and self.series['date']:
            date=self.series['date']
        try:
            if self.series:
                self.desk.calendar.edit_series(self.tid,self.series['id'],best_of=self.bo.currentData(),date=date,score=self.series['score'] if self.series['matches'] else [self.a.value(),self.b.value()],
                    label=self.label.text(),teams=[self.left.currentData(),self.right.currentData()],
                    map_choices={mid:box.currentData() for mid,(box,_) in self.map_boxes.items()} if self.series['matches'] else None)
            else:
                self.desk.calendar.add_series(self.tid,self.left.currentData(),self.right.currentData(),self.bo.currentData(),date,self.label.text())
        except (ValueError,OSError) as error:self.error.setText(str(error));return
        self.accept()


class CalendarPage(QWidget):
    def __init__(self,desk):
        super().__init__();self.desk=desk
        layout=QVBoxLayout(self);layout.setContentsMargins(0,0,0,0);layout.setSpacing(12)
        filters=QBoxLayout(QBoxLayout.Direction.LeftToRight);self.filter_row=filters;self.tournament=QComboBox();self.tournament.currentIndexChanged.connect(self.refresh);filters.addWidget(self.tournament,1)
        self.status=QComboBox()
        for name,key in [('Все серии','all'),('Текущие','live'),('Будущие','future'),('Завершённые','finished')]:self.status.addItem(name,key)
        self.status.currentIndexChanged.connect(self.refresh);filters.addWidget(self.status)
        self.add=primary('Создать серию',self.add_series);filters.addWidget(self.add);layout.addLayout(filters)
        self.view=table(['Серия / этап','Матч','Счёт','Формат','Дата и время','Статус'],minimum=320,stretch=1)
        self.view.cellDoubleClicked.connect(lambda *_:self.edit());layout.addWidget(self.view,1)
        bar=QBoxLayout(QBoxLayout.Direction.LeftToRight);self.action_row=bar;self.info=muted();bar.addWidget(self.info,1)
        self.remove_button=action('Удалить серию',self.remove);bar.addWidget(self.remove_button)
        self.edit_button=action('Редактировать',self.edit);bar.addWidget(self.edit_button)
        self.activate_button=primary('Подготовить эфир',self.activate);bar.addWidget(self.activate_button);layout.addLayout(bar)
        self.refresh()
    def set_workspace_width(self,width):
        direction=QBoxLayout.Direction.LeftToRight if width>=850 else QBoxLayout.Direction.TopToBottom
        self.filter_row.setDirection(direction);self.action_row.setDirection(direction)
    def refresh(self,*_):
        tid=self.tournament.currentData() if hasattr(self,'view') else None
        select_rows(self.tournament,self.desk.manager.tournament_store.list(),tid or self.desk.active_tournament(),'Нет турнира')
        tid=self.tournament.currentData();data=self.desk.manager.tournament_store.get(tid)
        names={t['id']:t['name'] for t in (data or {}).get('teams',[])}
        status=self.status.currentData()
        series=resolve_series(data or {})
        rows=[]
        for s in series:
            if status=='live' and s['status']!='live' or status=='future' and s['status'] not in ('pending','scheduled') or status=='finished' and not s['done']:continue
            a,b=[names.get(i,'—') for i in s['teams']]
            rows.append((s['id'],[s['label'] or 'Серия',a+'  —  '+b,f"{s['total'][0]} : {s['total'][1]}",
                  'BO'+str(s['bestOf']),s['date'].replace('T',' ')[:16] or '—',ui_text(self,STATUS[s['status']])],None))
        plan=(data or {}).get('competition',{})
        if status in ('all','future'):
            used={s.get('swissMatchNo') for s in series}
            for slot in plan.get('swissSlots',[]):
                if slot['number'] not in used:
                    rows.append((None,[f"S{slot['number']} · Раунд {slot['round']} · {slot['wins']}–{slot['losses']}",'Ожидает пар','—','BO'+str(plan['swiss']['bestOf']),slot['date'].replace('T',' ')[:16],'Ожидание'],None))
            if not any(s['bracket'] for s in series):
                slots=plan.get('playoffSlots',[])
                formats=plan.get('playoffSlotFormats',[plan.get('playoffBestOf',3)]*len(slots))
                for slot,best in sorted(zip(slots,formats),key=lambda item:item[0]['date']):
                    rows.append((None,[slot['label'],'Ожидает участников','—','BO'+str(best),slot['date'].replace('T',' ')[:16],'Ожидание'],None))
        fill_table(self.view,rows)
        self.info.setText(f'{len(rows)} · '+ui_text(self,'Выберите серию для подключения' if rows else 'Создайте серию или турнир'))
        enabled=bool(tid) and self.desk.can_edit()
        for c in (self.add,self.edit_button,self.activate_button,self.remove_button):c.setEnabled(enabled)
    def remove(self):
        ident=selected_id(self.view)
        if ident and self.desk.can_edit() and QMessageBox.question(self,'Удалить серию','Удалить выбранную свободную серию из календаря?')==QMessageBox.StandardButton.Yes:
            message(self,lambda:self.desk.calendar.remove_series(self.tournament.currentData(),ident),self.desk.refresh)
    def add_series(self):
        if self.desk.can_edit() and self.tournament.currentData():self.desk.series_dialog(self.tournament.currentData(),None)
    def edit(self):
        if selected_id(self.view) and self.desk.can_edit():self.desk.series_dialog(self.tournament.currentData(),selected_id(self.view))
    def activate(self):
        ident=selected_id(self.view)
        if ident and self.desk.can_edit():message(self,lambda:self.desk.activate_series(self.tournament.currentData(),ident))


class QuickSetup(QDialog):
    def __init__(self,desk,parent=None):
        super().__init__(parent)
        self.desk=desk;self.setWindowTitle('Быстрый старт');self.resize(900,650)
        self.resize(960,650)
        outer=QVBoxLayout(self);outer.setContentsMargins(18,18,18,18);outer.setSpacing(17)
        title=QLabel('Быстрый старт');title.setObjectName('workspaceHeading');outer.addWidget(title)
        progress=QHBoxLayout();self.steps=[]
        for caption in ('1. Команды','2. Игроки','3. HUD'):
            label=QLabel(caption);label.setObjectName('quickStep');label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.steps.append(label);progress.addWidget(label,1)
        outer.addLayout(progress)
        self.pages=QStackedWidget();outer.addWidget(self.pages,1)
        bar=QHBoxLayout();bar.addWidget(action('Отмена',self.reject));bar.addStretch()
        self.back_button=action('Назад',lambda:self.pages.setCurrentIndex(self.pages.currentIndex()-1));bar.addWidget(self.back_button)
        self.next_button=primary('Далее',self.next);bar.addWidget(self.next_button);outer.addLayout(bar)
        teams_page=QWidget();teams_page.setObjectName('scrollContent')
        row=QHBoxLayout(teams_page);self.teams=[]
        for label in ('Янтарные','Сапфировые'):
            group=QGroupBox(label);group.setObjectName('teamAmber' if not self.teams else 'teamSapphire')
            form=QVBoxLayout(group);chooser=QComboBox();self.teams.append(chooser);form.addWidget(chooser)
            form.addWidget(action('Создать команду…',lambda _,c=chooser:self.new_team(c)))
            picture=QLabel();picture.setAlignment(Qt.AlignmentFlag.AlignCenter);picture.setMinimumHeight(100)
            form.addWidget(picture,1)
            chooser.currentIndexChanged.connect(lambda _,c=chooser,p=picture:self.team_preview(c,p))
            row.addWidget(group,1)
        self.refresh_teams();self.pages.addWidget(teams_page)
        players=QWidget();players.setObjectName('scrollContent')
        layout=QVBoxLayout(players);line=QHBoxLayout();self.player_fields=[];self.player_groups=[]
        for index in range(2):
            group=QGroupBox();self.player_groups.append(group);group.setObjectName('teamAmber' if not index else 'teamSapphire')
            form=QFormLayout(group);fields=[]
            for i in range(6):
                chooser=QComboBox();fields.append(chooser);form.addRow('Игрок '+str(i+1),chooser)
            form.addRow(action('Добавить игрока…',lambda _,side=index:self.new_player(side)))
            self.player_fields.append(fields);line.addWidget(group,1)
        layout.addLayout(line)
        layout.addWidget(action('Заполнить по текущему матчу',self.fill_live))
        self.pages.addWidget(players)
        hud=QWidget();hud.setObjectName('scrollContent')
        form=QVBoxLayout(hud);self.hud=QComboBox()
        select_rows(self.hud,[(p.id,p.name+' · '+p.version) for p in desk.manager.hud_packages.all()],desk.manager.hud_library.selector.currentData())
        form.addWidget(self.hud)
        self.hud_preview=QLabel();self.hud_preview.setAlignment(Qt.AlignmentFlag.AlignCenter);self.hud_preview.setMinimumHeight(220)
        self.hud.currentIndexChanged.connect(self.refresh_hud_preview)
        form.addWidget(self.hud_preview,1)
        form.addWidget(action('Открыть предпросмотр',lambda:desk.manager.hud_library.preview_package(self.hud.currentData())))
        self.refresh_hud_preview()
        self.final_summary=muted();form.addWidget(self.final_summary);form.addStretch()
        self.pages.addWidget(hud)
        self.pages.currentChanged.connect(self.page_changed)
        self.page_changed(0)
        history=self.desk.manager.tournaments.history
        tid=self.desk.active_tournament()
        if tid:
            for field,local in zip(self.teams,(history.left,history.right)):
                ident=self.desk.directory.catalog_team(tid,local)
                field.setCurrentIndex(max(0,field.findData(ident)))
    def currentId(self):
        return self.pages.currentIndex()
    def next(self):
        if not self.validateCurrentPage():return
        if self.pages.currentIndex()==2:self.accept()
        else:self.pages.setCurrentIndex(self.pages.currentIndex()+1)
    def refresh_hud_preview(self,*_):
        path=Path(__file__).with_name('assets')/('hud-preview-'+str(self.hud.currentData())+'.png')
        if path.exists():
            self.hud_preview.setPixmap(QPixmap(str(path)).scaled(520,292,Qt.AspectRatioMode.KeepAspectRatio,Qt.TransformationMode.SmoothTransformation))
        else:self.hud_preview.setText('Откройте живой предпросмотр выбранного HUD.')
    def refresh_teams(self):
        for chooser in self.teams:
            select_rows(chooser,[(t['id'],t['name']) for t in self.desk.directory.teams()],chooser.currentData(),'Выберите команду')
    def team_preview(self,chooser,picture):
        profile=next((t for t in self.desk.directory.teams() if t['id']==chooser.currentData()),None)
        if profile and profile.get('logo'):picture.setPixmap(logo_image(profile['logo'],150))
        else:picture.setText(profile['name']+'\nЛоготип не загружен' if profile else 'Выберите команду из каталога')
    def new_team(self,chooser):
        dialog=ParticipantDialog('teams',self.desk.directory,parent=self)
        if dialog.exec()==QDialog.DialogCode.Accepted:self.refresh_teams();chooser.setCurrentIndex(chooser.findData(dialog.saved))
    def new_player(self,side):
        dialog=ParticipantDialog('players',self.desk.directory,parent=self,team_id=self.teams[side].currentData())
        if dialog.exec()==QDialog.DialogCode.Accepted:self.refresh_players(side)
    def refresh_players(self,side):
        team=self.teams[side].currentData()
        rows=[(p['id'],p['nickname']) for p in sorted(self.desk.directory.players(),key=lambda p:p.get('role')=='reserve') if p['teamId']==team and not p['coach']]
        self.player_groups[side].setTitle(self.teams[side].currentText())
        current=[f.currentData() for f in self.player_fields[side]]
        for i,chooser in enumerate(self.player_fields[side]):select_rows(chooser,rows,current[i] or (rows[i][0] if i<len(rows) else None),'Выберите игрока')
    def page_changed(self,page):
        for i,label in enumerate(self.steps):
            label.setProperty('current',i==page);label.style().unpolish(label);label.style().polish(label)
        self.back_button.setEnabled(page>0)
        self.next_button.setText('Применить и запустить' if page==2 else 'Далее')
        if page==1:
            for i in range(2):self.refresh_players(i)
        if page==2:self.final_summary.setText(self.teams[0].currentText()+'  —  '+self.teams[1].currentText()+'\n6 × 6 · '+('Только JSON' if self.desk.manager._json_only else 'HUD и JSON'))
    def fill_live(self):
        snapshot=self.desk.manager._telemetry.tournament_match() if self.desk.manager._telemetry else None
        if not snapshot or len(snapshot.get('teams',[]))!=2:
            QMessageBox.information(self,'Текущий матч','Ожидаю составы из Panorama.');return
        try:
            # Resolve exact game identities independently on each selected side.
            for group in snapshot['teams']:
                side=0 if group.get('side')==2 else 1
                team=self.teams[side].currentData()
                known=self.desk.directory.players()
                picks=[]
                for p in group.get('players',[]):
                    if not isinstance(p,dict):continue
                    account=_account(p.get('_accountId') or p.get('accountId'))
                    profile=next((x for x in known if account and x['accountId']==account),None)
                    if profile and profile['teamId']!=team:raise ValueError('Игрок '+profile['nickname']+' зарегистрирован в другой команде.')
                    if profile:picks.append(profile['id'])
                    else:picks.append(self.desk.directory.save_player({'nickname':p['name'],'accountId':account,'teamId':team}))
                self.refresh_players(side)
                for field,ident in zip(self.player_fields[side],picks):field.setCurrentIndex(field.findData(ident))
        except (ValueError,KeyError) as error:QMessageBox.warning(self,'Состав',str(error))
    def validateCurrentPage(self):
        if self.currentId()==0:
            teams=[t.currentData() for t in self.teams]
            if not all(teams) or len(set(teams))!=2:
                QMessageBox.warning(self,'Команды','Выберите две разные команды.');return False
        if self.currentId()==1:
            players=[c.currentData() for side in self.player_fields for c in side]
            if not all(players) or len(set(players))!=12:
                QMessageBox.warning(self,'Составы','Выберите 12 разных игроков, по шесть в каждой команде.');return False
        return True
    def accept(self):
        try:
            teams=[c.currentData() for c in self.teams]
            lineups={teams[i]:[c.currentData() for c in fields] for i,fields in enumerate(self.player_fields)}
            self.desk.quick_start(teams,lineups,self.hud.currentData())
        except (ValueError,OSError) as error:QMessageBox.warning(self,'Быстрый старт',str(error));return
        super().accept()
        self.desk.manager._launch()


class BroadcastDesk:
    def __init__(self,manager):
        self.manager=manager
        self.directory=BroadcastDirectory(manager.tournament_store)
        self.calendar=CompetitionCalendar(manager.tournament_store)
        self.teams=CatalogPage(self,'teams');self.players=CatalogPage(self,'players')
        self.tournaments=TournamentPage(self);self.matches=CalendarPage(self)
        self.teams.changed.connect(self.catalog_changed);self.players.changed.connect(self.catalog_changed)
        self._refreshing=False
    def catalog_changed(self):
        self.manager._sync_directory_names()
        if self.can_edit():self.manager.tournaments._refresh_local()
        self.refresh()
    def can_edit(self):
        return not self.manager.tournaments._slave
    def active_tournament(self):
        return self.manager.tournaments.tournament.currentData()
    def set_tournament(self,tid,left=None,right=None):
        settings=self.manager.settings
        settings.setValue('tournament/active',tid)
        for key,value in [('amber',left),('sapphire',right)]:
            if value:settings.setValue('tournament/'+key,value)
            else:settings.remove('tournament/'+key)
        settings.remove('tournament/sideMatchId')
        self.manager.tournaments._refresh_local()
    def refresh(self):
        if self._refreshing:return
        self._refreshing=True
        try:
            self.teams.refresh();self.players.refresh();self.tournaments.refresh();self.matches.refresh()
        finally:self._refreshing=False
    def create_tournament(self,name,teams,groups,group_bo,advance,fmt,playoff_bo,points,logo,*,existing=None,swiss=None):
        def prepare(data,local):
            data['seriesPoints']={'win':points['win'],'loss':points['loss']}
            if logo:data['logo']=validate_team_logo(logo)
            else:data.pop('logo',None)
            if swiss:configure_swiss(data,**swiss,playoff_format=fmt,playoff_best_of=playoff_bo,draw_points=points['draw'])
            else:configure_plan(data,[(chr(65+i),[local[t] for t in ids]) for i,ids in sorted(groups.items())],
                group_best_of=group_bo,advancing=advance,playoff_format=fmt,playoff_best_of=playoff_bo,draw_points=points['draw'])
        if existing:
            store=self.manager.tournament_store
            with store._lock,store._db:
                from .tournaments import _name,validate_tournament
                data=store.get(existing['id'])
                catalog=self.directory._merge_existing(self.directory._read())
                data['name']=_name(name)
                local=self.directory._assign_locked(catalog,data,teams,None)
                prepare(data,local)
                validate_tournament(data);store._write(data);self.directory._write(catalog)
            return existing['id']
        return self.directory.create_tournament(name,teams,prepare)
    def series_dialog(self,tid,ident):
        if not self.can_edit():return
        data=self.manager.tournament_store.get(tid)
        series=next((s for s in resolve_series(data or {}) if s['id']==ident),None)
        if ident and not series:return
        dialog=SeriesDialog(self,tid,series,self.manager)
        if dialog.exec()==QDialog.DialogCode.Accepted:
            if tid==self.active_tournament():
                self.manager.tournaments._refresh_local()
                self.process_match()
            self.refresh()
    def activate_series(self,tid,ident):
        if not self.can_edit():return
        series=self.calendar.activate(tid,ident)
        self.set_tournament(tid,*series['teams'])
        manager=self.manager
        manager._show_synced_series((series['bestOf'],*series['total']))
        manager._change_series()
        self.refresh()
        manager._open_section(manager._hud_section if not manager._json_only else manager._statistics_section)
        return series
    def quick_start(self,teams,lineups,hud):
        if not self.can_edit():raise ValueError('Подготовка доступна только на Main.')
        if len(teams)!=2 or len(set(teams))!=2 or any(len(lineups[t])!=6 for t in teams):raise ValueError('Выберите 6 × 6.')
        def prepare(data,ids):
            _plan(data)['series'].append(new_series(direct(ids[teams[0]]),direct(ids[teams[1]]),1))
        tid=self.directory.create_tournament('Быстрый матч '+datetime.now().strftime('%d.%m.%Y %H:%M'),teams,prepare,lineups=lineups)
        series_id=self.manager.tournament_store.get(tid)['competition']['series'][0]['id']
        self.manager.hud_library.selector.setCurrentIndex(self.manager.hud_library.selector.findData(hud))
        self.activate_series(tid,series_id)
    def open_quick(self):
        if self.can_edit():QuickSetup(self,self.manager).exec()
    def process_match(self):
        manager=self.manager
        if not self.can_edit():return
        tid=self.active_tournament()
        data=manager.tournaments.history.data
        if not tid or not data or not data.get('competition'):return
        current=manager._telemetry.tournament_match() if manager._telemetry else None
        ident=(current or {}).get('matchId')
        marked=manager.settings.value('tournament/sideMatchId','',type=str)
        observed=False
        if ident and str(ident)==marked and not (current or {}).get('matchEnded'):
            observed=self.calendar.observe(tid,ident,manager.tournaments.history.left,manager.tournaments.history.right)
        changed=self.calendar.merge_results(tid) or observed
        if changed:
            # Reload the actual persisted series and tournament before exporting.
            from .tournaments import TournamentHistory
            updated=manager.tournament_store.get(tid)
            history=manager.tournaments.history
            manager.tournaments.history=TournamentHistory(updated,history.left,history.right)
            data = updated
        plan = data['competition']
        series_id = plan.get('active') or plan['bindings'].get(str(ident))
        planned = next((r for r in resolve_series(data) if r['id'] == series_id), None)
        history = manager.tournaments.history
        if planned and set(planned['teams']) == {history.left, history.right}:
            a, b = planned['total']
            if planned['teams'][0] != history.left:
                a, b = b, a
            score = planned['bestOf'], a, b
            if manager._series != score:
                manager._show_synced_series(score)
                manager._change_series()
                changed = True
        if changed:
            self.refresh()
