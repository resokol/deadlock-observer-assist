"""Recognize the Windows Ctrl+V shortcut even with a Cyrillic key symbol."""

import sys

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtWidgets import QLineEdit, QPlainTextEdit, QTextEdit


class WindowsPaste(QObject):
    def eventFilter(self, widget, event):
        event_type = event.type()
        if (event_type not in (QEvent.Type.ShortcutOverride, QEvent.Type.KeyPress)
                or not isinstance(widget, (QLineEdit, QPlainTextEdit, QTextEdit))
                or widget.isReadOnly()
                or event.modifiers() != Qt.KeyboardModifier.ControlModifier
                or event.nativeVirtualKey() != 0x56):
            return False
        if event_type == QEvent.Type.ShortcutOverride:
            event.accept()
        else:
            widget.paste()
        return True


def install_windows_paste(app):
    if sys.platform == 'win32':
        app.windows_paste = WindowsPaste(app)
        app.installEventFilter(app.windows_paste)
