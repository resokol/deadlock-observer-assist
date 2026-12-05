"""Shared preview-first roster importer for HUD and Stat Manager."""
from pathlib import Path
from threading import Thread
from PySide6.QtCore import Signal, Qt
from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout,
    QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit, QPushButton, QSpinBox, QTableWidget,
    QTableWidgetItem, QVBoxLayout, QHeaderView, QAbstractItemView)
from .roster_sheet import (MAX_BYTES, MAX_ROWS, read_grid, detect_columns, parse_rosters, column_rosters,
                           block_rosters, fetch_google_csv)


class RosterImportDialog(QDialog):
    loaded=Signal(object,str)

    def __init__(self,parent=None,*,existing=()):
        super().__init__(parent)
        self.setWindowTitle('Импорт составов турнира')
        self.resize(830,640)
        layout=QVBoxLayout(self)
        hint=QLabel('Вставьте ячейки из Excel / Google Sheets, откройте CSV/TSV или загрузите Google-таблицу. '
                    'Предпросмотр ничего не меняет. После подтверждения составы дополняются, существующие матчи не удаляются.')
        hint.setWordWrap(True);layout.addWidget(hint)
        row=QHBoxLayout()
        self.url=QLineEdit(placeholderText='https://docs.google.com/spreadsheets/…')
        self.fetch=QPushButton('Загрузить таблицу')
        self.file=QPushButton('Открыть CSV/TSV…')
        self.fetch.clicked.connect(self._fetch)
        self.file.clicked.connect(self._file)
        row.addWidget(self.url,1);row.addWidget(self.fetch);row.addWidget(self.file);layout.addLayout(row)
        if existing:
            self.existing_button=QPushButton('Показать зарегистрированные ники и Steam ID')
            self.existing_button.clicked.connect(lambda:self._show_existing(existing))
            layout.addWidget(self.existing_button)
        self.text=QPlainTextEdit(placeholderText='Вставьте скопированные ячейки здесь')
        self.text.setMaximumHeight(145); layout.addWidget(self.text)
        form=QFormLayout()
        self.mode=QComboBox()
        self.mode.addItem('Автоматически','auto')
        self.mode.addItem('Блоки команд (Captain / Player / Stand-in)','blocks')
        self.mode.addItem('Выбрать столбцы вручную','columns')
        form.addRow('Формат',self.mode)
        self.header=QSpinBox();self.header.setRange(1,MAX_ROWS);form.addRow('Строка заголовков',self.header)
        self.columns={}
        for field,label in [('team','Команда'),('name','Турнирный ник'),('account','Steam ID (необязательно)'),('role','Роль (необязательно)')]:
            combo=QComboBox();self.columns[field]=combo;form.addRow(label,combo)
        layout.addLayout(form)
        self.preview=QPushButton('Предпросмотр')
        self.preview.clicked.connect(self._refresh)
        layout.addWidget(self.preview)
        self.status=QLabel();self.status.setWordWrap(True);self.status.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.status)
        self.table=QTableWidget(0,4)
        self.table.setHorizontalHeaderLabels(['Команда','Турнирный ник','Steam ID','Роль'])
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.DoubleClicked | QAbstractItemView.EditTrigger.EditKeyPressed)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        layout.addWidget(self.table,1)
        buttons=QDialogButtonBox()
        self.confirm=buttons.addButton('Импортировать составы',QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.addButton('Отмена',QDialogButtonBox.ButtonRole.RejectRole)
        buttons.accepted.connect(self._confirm);buttons.rejected.connect(self.reject);layout.addWidget(buttons)
        self.entries=[];self.rows=[]
        self.confirm.setEnabled(False)
        self.text.textChanged.connect(self._text_changed)
        self.mode.currentIndexChanged.connect(self._mode)
        self.header.valueChanged.connect(self._columns)
        for c in self.columns.values():c.currentIndexChanged.connect(self._invalidate)
        self.loaded.connect(self._loaded)
        self._mode()

    def _text_changed(self,*_):
        if self.mode.currentData()=='columns':
            self._columns()
        self._invalidate()

    def _show_existing(self,existing):
        import csv
        from io import StringIO
        out=StringIO()
        writer=csv.writer(out,delimiter='\t')
        writer.writerow(['Team','Nickname','Steam ID','Role'])
        for r in existing:
            writer.writerow([r.team,r.name,r.account or '',r.role])
        self.mode.setCurrentIndex(self.mode.findData('auto'))
        self.text.setPlainText(out.getvalue())
        self._refresh()

    def _confirm(self):
        if not self.entries:
            return
        from .roster_sheet import RosterEntry,account_id,_check
        try:
            entries=_check([RosterEntry(r.team,r.name,account_id(self.table.item(i,2).text()),r.role)
                            for i,r in enumerate(self.entries)])
        except ValueError as error:
            self.status.setText(str(error));return
        self.entries=entries
        self.accept()

    def _invalidate(self,*_):
        self.entries=[];self.confirm.setEnabled(False)
        self.status.setText('Нажмите «Предпросмотр», чтобы проверить состав.')

    def _mode(self,*_):
        enabled=self.mode.currentData()=='columns'
        self.header.setEnabled(enabled)
        for c in self.columns.values():c.setEnabled(enabled)
        if enabled:
            try:self.rows=read_grid(self.text.toPlainText())
            except ValueError:self.rows=[]
            found=detect_columns(self.rows)
            self.header.setValue(found[0]+1 if found else 1)
            self._columns()
        self._invalidate()

    def _columns(self,*_):
        if self.mode.currentData()!='columns':return
        try:self.rows=read_grid(self.text.toPlainText())
        except ValueError:self.rows=[]
        row=self.rows[self.header.value()-1] if self.header.value()<=len(self.rows) else []
        width=max((len(r) for r in self.rows),default=0)
        auto=detect_columns(self.rows)
        for field,c in self.columns.items():
            previous=c.currentData()
            c.blockSignals(True);c.clear();c.addItem('— не выбран —',None)
            for j in range(width):c.addItem(f'{j+1}: {row[j] if j<len(row) else ""}',j)
            suggested=auto[1].get(field) if auto and auto[0]==self.header.value()-1 else None
            if previous is not None and previous<width:suggested=previous
            c.setCurrentIndex(max(0,c.findData(suggested)));c.blockSignals(False)
        self._invalidate()

    def _refresh(self):
        try:
            self.rows=read_grid(self.text.toPlainText())
            mode=self.mode.currentData()
            if mode=='blocks':entries=block_rosters(self.rows)
            elif mode=='columns':
                mapping={k:c.currentData() for k,c in self.columns.items() if c.currentData() is not None}
                entries=column_rosters(self.rows,self.header.value()-1,mapping)
            else:entries=parse_rosters(self.rows)
        except ValueError as error:
            self.table.setRowCount(0);self._invalidate();self.status.setText(str(error));return
        self.entries=entries
        self.table.setUpdatesEnabled(False)
        try:
            self.table.setRowCount(len(entries))
            for i,r in enumerate(entries):
                for j,v in enumerate((r.team,r.name,str(r.account or ''),r.role)):
                    item=QTableWidgetItem(v)
                    if j!=2:item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                    self.table.setItem(i,j,item)
        finally:
            self.table.setUpdatesEnabled(True)
        self.status.setText(f'Команд: {len({r.team.casefold() for r in entries})} · Игроков: {len(entries)} · Steam ID: {sum(bool(r.account) for r in entries)}. '
                            'Проверьте составы; пустые ID допустимы, Steam ID можно исправить в таблице двойным щелчком.')
        self.confirm.setEnabled(True)

    def _file(self):
        path,_=QFileDialog.getOpenFileName(self,'Импорт составов','','CSV / TSV / TXT (*.csv *.tsv *.txt)')
        if not path:return
        try:
            with Path(path).open('rb') as f:body=f.read(MAX_BYTES+1)
            if len(body)>MAX_BYTES:raise ValueError('Таблица слишком большая.')
            data=body.decode('utf-8-sig')
        except (OSError,ValueError) as error:
            self.status.setText(str(error));return
        self.text.setPlainText(data)
        if self.mode.currentData()=='columns':self._columns()
        self._refresh()

    def _fetch(self):
        url=self.url.text().strip()
        self.fetch.setEnabled(False);self.status.setText('Загрузка CSV…')
        def work():
            try:result=fetch_google_csv(url);error=''
            except (OSError,ValueError) as exc:result=None;error=str(exc)
            try:self.loaded.emit(result,error)
            except RuntimeError:pass
        Thread(target=work,daemon=True,name='roster-sheet').start()

    def _loaded(self,data,error):
        self.fetch.setEnabled(True)
        if error:
            self.status.setText('Не удалось загрузить: '+error);return
        self.text.setPlainText(data)
        if self.mode.currentData()=='columns':self._columns()
        self._refresh()
