"""On/off controls shared by HUD Manager and every package settings dialog."""
from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QColor, QPainter, QPalette, QPen
from PySide6.QtWidgets import QCheckBox

from .i18n_qt import ui_text


class HudElementSwitch(QCheckBox):
    """Native checkbox accessibility, with a large hit area and a trailing switch."""
    def __init__(self, label, parent=None, *, stock=False):
        super().__init__(label, parent)
        self.stock = stock
        self.setMinimumHeight(29)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        if stock:
            self.setToolTip('Выключите, чтобы при следующем запуске вернуть элемент игры.')

    def sizeHint(self):
        size = super().sizeHint()
        return QSize(size.width() + (70 if self.stock else 30), max(29, size.height()))

    def minimumSizeHint(self):
        return QSize(140, self.sizeHint().height())

    def hitButton(self, pos):
        return self.rect().contains(pos)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if not self.isEnabled():
            painter.setOpacity(.48)
        y = (self.height() - 20) // 2
        x = self.width() - 41
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor('#1e9659' if self.isChecked() else '#636966'))
        painter.drawRoundedRect(x, y, 37, 20, 10, 10)
        painter.setBrush(QColor('white'))
        painter.drawEllipse(x + (19 if self.isChecked() else 2), y + 2, 16, 16)
        color = self.palette().color(QPalette.ColorRole.WindowText)
        painter.setPen(color)
        label = self.rect().adjusted(4, 0, -89 if self.stock else -49, 0)
        text = self.fontMetrics().elidedText(self.text(), Qt.TextElideMode.ElideRight, label.width())
        painter.drawText(label, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, text)
        if self.stock:
            font = self.font()
            font.setPixelSize(11)
            painter.setFont(font)
            painter.setPen(self.palette().color(QPalette.ColorRole.WindowText))
            painter.drawText(self.rect().adjusted(x-44,0,-49,0), Qt.AlignmentFlag.AlignCenter,
                             'HUD' if self.isChecked() else ui_text(self, 'Игра'))
        if self.hasFocus():
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(self.palette().highlight().color(), 1))
            painter.drawRoundedRect(self.rect().adjusted(0,0,-1,-1), 5, 5)
