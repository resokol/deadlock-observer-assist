"""Reversible Qt UI language switching without reconstructing live managers."""

from PySide6.QtCore import QEvent, QObject, QSignalBlocker, QTimer, Qt, Signal
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QAbstractButton, QApplication, QComboBox, QDialog, QDoubleSpinBox, QGroupBox,
    QInputDialog, QLabel, QLineEdit, QMenu, QMessageBox, QSpinBox, QTabBar, QTableWidget,
    QTreeWidget, QWidget,
)

from .i18n import source_text, tr


USER_TEXT_ROLE = Qt.ItemDataRole.UserRole + 91


def ui_text(widget, text, **values):
    """Translate before opening native dialogs, whose captions are set at creation."""
    window = widget
    while window is not None:
        language = getattr(window, 'language', None)
        if isinstance(language, LanguageController):
            return language.tr(text, **values)
        window = window.parentWidget()
    return tr(text, **values)


class LanguageController(QObject):
    languageChanged = Signal(str)

    def __init__(self, window, settings, *, show_selector=True):
        super().__init__(window)
        self.window, self.settings = window, settings
        value = settings.value('language', 'ru', type=str)
        self.language = value if value in ('ru', 'en') else 'ru'
        self.selector = QComboBox(window)
        self.selector.setObjectName('languageSelector')
        self.selector.setAccessibleName('Language / Язык')
        self.selector.addItem('Русский', 'ru')
        self.selector.addItem('English', 'en')
        self.selector.setCurrentIndex(self.selector.findData(self.language))
        self.selector.currentIndexChanged.connect(lambda: self.set_language(self.selector.currentData()))
        if not show_selector:
            self.selector.hide()
        self._busy = False
        self.timer = QTimer(self, interval=250)
        self.timer.timeout.connect(self.retranslate)
        self.show_timer = QTimer(self, interval=0, singleShot=True)
        self.show_timer.timeout.connect(self.retranslate)
        self.window.installEventFilter(self)
        if self.window.isVisible():
            self._watch_children()
        self.retranslate()

    def tr(self, text, **values):
        return tr(text, self.language, **values)

    def set_language(self, language):
        if language not in ('ru', 'en'):
            raise ValueError('Unsupported UI language.')
        self.language = language
        self.settings.setValue('language', language)
        self.settings.sync()
        with QSignalBlocker(self.selector):
            self.selector.setCurrentIndex(self.selector.findData(language))
        self.retranslate()
        self.languageChanged.emit(language)

    def eventFilter(self, watched, event):
        event_type = event.type()
        if watched is self.window:
            if event_type == QEvent.Type.Show:
                self._watch_children()
            elif event_type == QEvent.Type.Hide:
                self.timer.stop()
                self.show_timer.stop()
                QApplication.instance().removeEventFilter(self)
        if event_type == QEvent.Type.Show and isinstance(watched, QWidget):
            parent = watched
            while parent is not None and parent is not self.window:
                parent = parent.parentWidget()
            if parent is self.window:
                if isinstance(watched, (QDialog, QMenu)):
                    self.retranslate()
                else:
                    self.show_timer.start()
        return False

    def _watch_children(self):
        if not self.timer.isActive():
            QApplication.instance().installEventFilter(self)
            self.timer.start()

    def _translate(self, text):
        return self.tr(source_text(text)) if isinstance(text, str) else text

    def _property(self, widget, getter, setter):
        value = getattr(widget, getter)()
        if not value:
            return
        key = f'i18n:{getter}'
        previous = widget.property(key)
        source = previous[0] if previous and value == previous[1] else source_text(value)
        translated = self.tr(source)
        if value != translated:
            widget.setProperty(key, [source, translated])
            getattr(widget, setter)(translated)

    def retranslate(self):
        if self._busy:
            return
        self._busy = True
        try:
            for widget in [self.window, *self.window.findChildren(QWidget)]:
                if widget is self.selector:
                    continue
                user_text = widget.property('i18nUserData')
                for getter, setter in (
                    ('toolTip', 'setToolTip'), ('statusTip', 'setStatusTip'),
                    ('whatsThis', 'setWhatsThis'), ('accessibleName', 'setAccessibleName'),
                    ('accessibleDescription', 'setAccessibleDescription'), ('windowTitle', 'setWindowTitle'),
                ):
                    if getter == 'accessibleName' and widget.property('i18nUserAccessibleName'):
                        continue
                    self._property(widget, getter, setter)
                if isinstance(widget, (QLabel, QAbstractButton)) and not user_text:
                    self._property(widget, 'text', 'setText')
                if isinstance(widget, QGroupBox):
                    self._property(widget, 'title', 'setTitle')
                if isinstance(widget, QMessageBox):
                    self._property(widget, 'text', 'setText')
                    self._property(widget, 'informativeText', 'setInformativeText')
                if isinstance(widget, QInputDialog):
                    self._property(widget, 'labelText', 'setLabelText')
                if isinstance(widget, QLineEdit):
                    self._property(widget, 'placeholderText', 'setPlaceholderText')
                if isinstance(widget, (QSpinBox, QDoubleSpinBox)):
                    self._property(widget, 'prefix', 'setPrefix')
                    self._property(widget, 'suffix', 'setSuffix')
                if isinstance(widget, QComboBox) and not widget.isEditable() and not user_text:
                    with QSignalBlocker(widget):
                        for index in range(widget.count()):
                            if widget.itemData(index, USER_TEXT_ROLE):
                                continue
                            value = widget.itemText(index)
                            translated = self._translate(value)
                            if value != translated:
                                widget.setItemText(index, translated)
                if isinstance(widget, QTabBar):
                    for index in range(widget.count()):
                        value = widget.tabText(index)
                        translated = self._translate(value)
                        if value != translated:
                            widget.setTabText(index, translated)
                if isinstance(widget, QTableWidget):
                    for index in range(widget.columnCount()):
                        item = widget.horizontalHeaderItem(index)
                        if item:
                            item.setText(self._translate(item.text()))
                if isinstance(widget, QTreeWidget):
                    item = widget.headerItem()
                    if item is not None:
                        for index in range(widget.columnCount()):
                            item.setText(index, self._translate(item.text(index)))
            for action in self.window.findChildren(QAction):
                if not action.property('i18nUserData'):
                    self._property(action, 'text', 'setText')
                    self._property(action, 'toolTip', 'setToolTip')
        finally:
            self._busy = False
