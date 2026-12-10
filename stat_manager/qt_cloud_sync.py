"""Compact operator dialog for persistent, explicitly managed sheet tabs."""
from dataclasses import replace
from datetime import datetime
from PySide6.QtCore import Qt,QSignalBlocker
from PySide6.QtWidgets import (QDialog,QVBoxLayout,QFormLayout,QHBoxLayout,QLabel,QLineEdit,
    QPushButton,QFileDialog,QSpinBox,QTableWidget,QTableWidgetItem,QHeaderView,QAbstractItemView,QMessageBox)
from .cloud_sync import CloudBinding, service_account_email, supported_dataset, SyncStatus, DEFAULT_INTERVAL, MIN_INTERVAL, MAX_INTERVAL


class CloudSyncDialog(QDialog):
    def __init__(self,parent,translate,*,dataset,title,bindings,defaults,persist,statuses,choose_dataset=None):
        super().__init__(parent)
        self.t=translate
        self.dataset,self.title=dataset,title
        self.bindings=tuple(bindings)
        self.persist=persist
        self.statuses=statuses
        self.setWindowTitle(self.t('Автообновление Google Sheets'))
        self.resize(900,560)
        layout=QVBoxLayout(self)
        form=QFormLayout()
        selected=QLabel(title if supported_dataset(dataset) else self.t('Выберите табличный набор данных.'))
        selected.setWordWrap(True)
        dataset_row=QHBoxLayout()
        dataset_row.addWidget(selected,1)
        if choose_dataset:
            choose=QPushButton(self.t('Выбрать данные…'))
            def select_dataset():
                selection=choose_dataset(self)
                if selection:
                    self.dataset,self.title,tab=selection
                    selected.setText(self.title)
                    self.tab.setText(tab)
                    self.connect_button.setEnabled(supported_dataset(self.dataset))
            choose.clicked.connect(select_dataset)
            dataset_row.addWidget(choose)
        form.addRow(self.t('Выбранный набор'),dataset_row)
        self.link=QLineEdit(defaults.get('spreadsheet',''))
        self.link.setPlaceholderText('https://docs.google.com/spreadsheets/d/…')
        form.addRow(self.t('Ссылка Google Sheets'),self.link)
        self.tab=QLineEdit(defaults.get('tab',''))
        self.tab.setPlaceholderText(self.t('Отдельная вкладка для DSM'))
        form.addRow(self.t('Вкладка'),self.tab)
        self.credentials=QLineEdit(defaults.get('credentials',''))
        key_row=QHBoxLayout();key_row.addWidget(self.credentials,1)
        browse=QPushButton(self.t('Выбрать…'));browse.clicked.connect(self.browse_key);key_row.addWidget(browse)
        form.addRow(self.t('Сервисный аккаунт'),key_row)
        self.interval=self.interval_box(DEFAULT_INTERVAL)
        form.addRow(self.t("Интервал, с"),self.interval)
        self.email=QLabel();self.email.setWordWrap(True)
        form.addRow(self.email)
        self.credentials.textChanged.connect(self.update_email)
        self.update_email()
        layout.addLayout(form)
        hint=QLabel(self.t('Включите Google Sheets API и предоставьте сервисному аккаунту доступ редактора. DSM будет полностью обновлять только указанную вкладку.'))
        hint.setWordWrap(True);layout.addWidget(hint)
        self.connect_button=QPushButton(self.t('Подключить автообновление'))
        self.connect_button.setObjectName('primary')
        self.connect_button.setEnabled(supported_dataset(dataset))
        self.connect_button.clicked.connect(self.add_binding);layout.addWidget(self.connect_button)
        layout.addWidget(QLabel(self.t('Подключённые выгрузки')))
        self.table=QTableWidget(0,6)
        self.table.setHorizontalHeaderLabels([self.t(k) for k in ('Вкл.','Набор данных','Вкладка','Статус','Обновлено')])
        self.table.setHorizontalHeaderItem(5,QTableWidgetItem(self.t('Интервал, с')))
        self.table.verticalHeader().hide()
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        header=self.table.horizontalHeader()
        header.setSectionResizeMode(0,QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1,QHeaderView.ResizeMode.Stretch)
        for col in (2,3,4,5):header.setSectionResizeMode(col,QHeaderView.ResizeMode.ResizeToContents)
        self.table.itemChanged.connect(self.change_enabled)
        layout.addWidget(self.table,1)
        self.notice=QLabel();self.notice.setWordWrap(True);layout.addWidget(self.notice)
        footer=QHBoxLayout()
        remove=QPushButton(self.t('Удалить привязку'));remove.clicked.connect(self.remove_binding);footer.addWidget(remove)
        footer.addStretch(1)
        close=QPushButton(self.t('Закрыть'));close.clicked.connect(self.accept);footer.addWidget(close)
        layout.addLayout(footer)
        self.refresh_bindings()

    def browse_key(self):
        path,_=QFileDialog.getOpenFileName(self,self.t('Сервисный аккаунт'),self.credentials.text(),'JSON (*.json)')
        if path:self.credentials.setText(path)

    def update_email(self,*_):
        try:
            email=service_account_email(self.credentials.text())
        except ValueError:
            email=''
        self.email.setText(self.t('Доступ редактора для: {email}').format(email=email) if email else '')

    def add_binding(self):
        try:
            binding=CloudBinding.create(self.dataset,self.title,self.link.text(),self.tab.text(),self.credentials.text(),self.interval.value())
            if any(b.target==binding.target for b in self.bindings):
                raise ValueError('Эта вкладка уже подключена. Используйте или удалите прежнюю привязку.')
        except ValueError as error:
            self.notice.setText(self.t(str(error)));return
        if QMessageBox.question(self,self.t('Подключить автообновление'),self.t(
                'Вкладка «{tab}» будет полностью обновляться Stat Manager. Если она уже существует, её ячейки будут заменены. Другие вкладки не изменятся. Продолжить?'
                ).format(tab=binding.tab),QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No)!=QMessageBox.StandardButton.Yes:return
        if self.persist((*self.bindings,binding),{'spreadsheet':binding.spreadsheet,'credentials':binding.credentials}):
            self.bindings=(*self.bindings,binding)
            self.notice.setText(self.t('Привязка добавлена. Обновление начнётся автоматически.'))
            self.tab.clear()
            self.refresh_bindings()
        else:self.notice.setText(self.t('Не удалось сохранить настройки.'))

    def refresh_bindings(self):
        with QSignalBlocker(self.table):
            self.table.setRowCount(len(self.bindings))
            for row,b in enumerate(self.bindings):
                check=QTableWidgetItem()
                check.setFlags(Qt.ItemFlag.ItemIsUserCheckable|Qt.ItemFlag.ItemIsEnabled|Qt.ItemFlag.ItemIsSelectable)
                check.setCheckState(Qt.CheckState.Checked if b.enabled else Qt.CheckState.Unchecked)
                check.setData(Qt.ItemDataRole.UserRole,b.id)
                self.table.setItem(row,0,check)
                for col,value in ((1,b.title),(2,b.tab),(3,''),(4,'')):
                    item=QTableWidgetItem(value)
                    self.table.setItem(row,col,item)
                    if col==1:item.setToolTip(b.title)
                interval=self.interval_box(b.interval_seconds)
                interval.editingFinished.connect(lambda ident=b.id,box=interval:self.change_interval(ident,box))
                self.table.setCellWidget(row,5,interval)
            self.refresh_status()

    def interval_box(self,value):
        box=QSpinBox()
        box.setRange(MIN_INTERVAL,MAX_INTERVAL)
        box.setValue(value)
        box.setKeyboardTracking(False)
        box.setAccessibleName(self.t('Интервал, с'))
        return box

    def change_interval(self,ident,box):
        original=next((b for b in self.bindings if b.id==ident),None)
        if original is None or box.value()==original.interval_seconds:return
        changed=tuple(replace(b,interval_seconds=box.value()) if b.id==ident else b for b in self.bindings)
        if self.persist(changed):
            self.bindings=changed
        else:
            with QSignalBlocker(box):box.setValue(original.interval_seconds)
            self.notice.setText(self.t('Не удалось сохранить настройки.'))

    def refresh_status(self):
        statuses=self.statuses()
        with QSignalBlocker(self.table):
            for row,b in enumerate(self.bindings):
                status=statuses.get(b.id,SyncStatus())
                caption=('Отключено' if not b.enabled else
                         {'waiting':'Ожидание данных','synced':'Обновлено','error':'Ошибка синхронизации'}.get(status.state,status.state))
                cell=self.table.item(row,3)
                if cell:
                    cell.setText(self.t(caption) if status.state!='error' or not b.enabled else self.t(status.message))
                    cell.setToolTip(self.t(status.message) if b.enabled else '')
                stamp=self.table.item(row,4)
                if stamp:stamp.setText(datetime.fromtimestamp(status.last_sync).strftime('%d.%m %H:%M:%S') if status.last_sync else '—')

    def change_enabled(self,item):
        if item.column()!=0:return
        ident=item.data(Qt.ItemDataRole.UserRole)
        enabled=item.checkState()==Qt.CheckState.Checked
        changed=tuple(replace(b,enabled=enabled) if b.id==ident else b for b in self.bindings)
        if self.persist(changed):
            self.bindings=changed
        else:self.notice.setText(self.t('Не удалось сохранить настройки.'))
        self.refresh_bindings()

    def remove_binding(self):
        selected=self.table.currentRow()
        if not 0<=selected<len(self.bindings):return
        changed=tuple(b for i,b in enumerate(self.bindings) if i!=selected)
        if self.persist(changed):
            self.bindings=changed
            self.notice.setText(self.t('Привязка удалена. Данные в Google Sheets сохранены.'))
            self.refresh_bindings()
        else:self.notice.setText(self.t('Не удалось сохранить настройки.'))
