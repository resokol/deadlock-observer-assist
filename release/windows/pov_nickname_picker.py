"""Search the existing tournament catalogue inside the nickname selector."""

from PySide6.QtCore import QEvent, QStringListModel, Qt
from PySide6.QtWidgets import QComboBox, QCompleter


class TournamentNicknamePicker(QComboBox):
    def enable_search(self):
        self.setEditable(True)
        self.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        editor = self.lineEdit()
        editor.setReadOnly(True)
        editor.installEventFilter(self)
        editor.setToolTip('Дважды щёлкните по полю или начните печатать, чтобы найти ник.')
        catalogue = QStringListModel([self.itemText(row) for row in range(1, self.count())], self)
        complete = QCompleter(catalogue, self)
        complete.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        complete.setFilterMode(Qt.MatchFlag.MatchStartsWith)
        self.setCompleter(complete)
        complete.activated[str].connect(self._choose_nickname)
        self.activated.connect(self._end_search)
        editor.editingFinished.connect(self._end_search)

    def setCurrentText(self, nickname):
        index = self.findText(nickname)
        if index >= 0:
            self.setCurrentIndex(index)

    def _begin_search(self):
        editor = self.lineEdit()
        editor.setReadOnly(False)
        editor.selectAll()

    def _end_search(self, *_):
        self.lineEdit().setReadOnly(True)
        self.setEditText(self.itemText(self.currentIndex()))

    def _choose_nickname(self, nickname):
        index = self.findText(nickname)
        if index > 0:
            self.setCurrentIndex(index)
        self._end_search()

    def eventFilter(self, obj, event):
        editor = self.lineEdit()
        if obj is editor and event.type() == QEvent.Type.MouseButtonDblClick and event.button() == Qt.MouseButton.LeftButton:
            self._begin_search()
            return True
        if obj is editor and event.type() == QEvent.Type.KeyPress:
            if event.key() == Qt.Key.Key_Escape and not editor.isReadOnly():
                self.completer().popup().hide()
                self._end_search()
                return True
            if (editor.isReadOnly() and event.text().isprintable() and event.text().strip()
                    and not event.modifiers() & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.MetaModifier)):
                self._begin_search()
        return super().eventFilter(obj, event)
