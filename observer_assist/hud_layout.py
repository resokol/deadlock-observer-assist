"""Operator controls for the fitted HTML preview. Drafts never leave this page."""

import json

from PySide6.QtCore import QSignalBlocker, Qt, QTimer
from PySide6.QtWidgets import (
    QFormLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
    QPushButton, QSpinBox, QVBoxLayout, QWidget,
)
from shiboken6 import isValid

from .hud_packages import DEFAULT_ID
from .i18n_qt import USER_TEXT_ROLE, ui_text


class HudLayoutEditor(QWidget):
    def __init__(self, preview, package, saved):
        super().__init__()
        self.preview = preview
        self.package = package
        self.draft = dict(saved)
        self.ready = False
        self.pending = False
        self.setObjectName('scrollContent')
        layout = QVBoxLayout(self)
        tip = QLabel('Перетащите блок в предпросмотре. Alt выбирает деталь, Shift отключает привязку. Бирюзовые линии показывают выравнивание, золотые — равные промежутки.')
        tip.setWordWrap(True)
        layout.addWidget(tip)
        self.search = QLineEdit()
        self.search.setPlaceholderText('Найти элемент')
        layout.addWidget(self.search)
        self.targets = QListWidget()
        self.targets.setMinimumHeight(80)
        layout.addWidget(self.targets, 1)
        self.search.textChanged.connect(self._filter)
        self.targets.currentItemChanged.connect(self._select)
        form = QFormLayout()
        self.axes = []
        for title, low, high, suffix in [('Смещение X', -3840, 3840, ' px'), ('Смещение Y', -2160, 2160, ' px'),
                                         ('Масштаб', 10, 400, ' %')]:
            control = QSpinBox()
            control.setRange(low, high)
            control.setSuffix(suffix)
            control.setKeyboardTracking(False)
            control.valueChanged.connect(self._write)
            form.addRow(title, control)
            self.axes.append(control)
        layout.addLayout(form)
        buttons = QHBoxLayout()
        for title, action in [('Сбросить элемент', self._reset_one), ('Сбросить всё', self._reset_all)]:
            button = QPushButton(title)
            button.clicked.connect(action)
            buttons.addWidget(button)
        layout.addLayout(buttons)
        note = QLabel('Смещения заданы для 1920 × 1080. Штатные элементы Deadlock остаются на своих местах.')
        note.setWordWrap(True)
        note.setObjectName('subtle')
        layout.addWidget(note)
        self.poll = QTimer(self, interval=80)
        self.poll.timeout.connect(self._read_drag)
        self.setEnabled(False)
        preview.loadFinished.connect(self._loaded)

    def _js(self, method, *args, callback=None):
        values = ','.join(json.dumps(arg) for arg in args)
        script = f'window.dhmLayout?.{method}({values})'
        if callback is None:
            self.preview.page().runJavaScript(script)
        else:
            # Qt 6.8 does not consistently convert nested JS arrays to Python.
            def receive(result):
                if isValid(self):
                    callback(json.loads(result) if result else None)
            self.preview.page().runJavaScript(f'JSON.stringify({script})', 0, receive)

    def _loaded(self, ok):
        if ok:
            self._js('init', self.draft, ui_text(self, 'Название турнира') == 'Tournament name',
                     'paper.js' in self.package.files, self.package.id == DEFAULT_ID, callback=self._populate)

    def _populate(self, choices):
        if not choices:
            return
        with QSignalBlocker(self.targets):
            self.targets.clear()
            for key, label in choices:
                item = QListWidgetItem(label)
                item.setData(Qt.ItemDataRole.UserRole, key)
                item.setData(USER_TEXT_ROLE, True)
                self.targets.addItem(item)
        self.ready = True
        self.setEnabled(True)
        self.targets.setCurrentRow(0)
        self.activate(self.isVisible())

    def _filter(self, text):
        for i in range(self.targets.count()):
            item = self.targets.item(i)
            item.setHidden(text.casefold() not in item.text().casefold())
        if self.targets.currentItem() and self.targets.currentItem().isHidden():
            self.targets.setCurrentRow(next((i for i in range(self.targets.count())
                                             if not self.targets.item(i).isHidden()), -1))

    def _key(self):
        item = self.targets.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def _select(self, *_):
        self._show_position()
        self._js('edit', self.isVisible(), self._key())

    def _show_position(self):
        for control, value in zip(self.axes, self.draft.get(self._key(), (0, 0, 100))):
            with QSignalBlocker(control):
                control.setValue(value)
                control.setEnabled(bool(self._key()))

    def _write(self, *_):
        key = self._key()
        if key:
            pos = [control.value() for control in self.axes]
            self.draft[key] = pos
            self._js('write', key, pos)

    def _reset_one(self):
        self.draft.pop(self._key(), None)
        self._show_position()
        self._write()

    def _reset_all(self):
        self.draft.clear()
        self._js('reset')
        self._show_position()

    def activate(self, enabled):
        if self.ready:
            self._js('edit', enabled, self._key())
            if enabled:
                self.poll.start()
            else:
                self.poll.stop()

    def _read_drag(self):
        if not self.pending:
            self.pending = True
            self._js('read', callback=self._dragged)

    def _dragged(self, data):
        self.pending = False
        if not data:
            return
        key, pos = data
        self.draft[key] = pos
        with QSignalBlocker(self.targets):
            for i in range(self.targets.count()):
                item = self.targets.item(i)
                if item.data(Qt.ItemDataRole.UserRole) == key:
                    if item.isHidden():
                        self.search.clear()
                    self.targets.setCurrentItem(item)
                    self._show_position()
                    break

    def finish(self, done):
        # A mouse release followed immediately by Save can beat the poll.
        def commit(values):
            if isinstance(values, dict):
                self.draft = values
            done()
        self.poll.stop()
        self._js('values', callback=commit)
