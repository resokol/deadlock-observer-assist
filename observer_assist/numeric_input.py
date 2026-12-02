"""Keep mouse-wheel scrolling from accidentally changing numeric HUD settings."""
from PySide6.QtCore import QEvent, QObject
from PySide6.QtWidgets import QAbstractSlider, QAbstractSpinBox, QComboBox, QScrollBar


class NumericWheelFilter(QObject):
    def eventFilter(self, widget, event):
        if event.type() != QEvent.Type.Wheel:
            return False
        numeric = isinstance(widget, QAbstractSpinBox) or (
            isinstance(widget, QAbstractSlider) and not isinstance(widget, QScrollBar))
        numeric_choice = isinstance(widget, QComboBox) and widget.property('numericSetting')
        if numeric or numeric_choice:
            event.ignore()
            return True
        return False


def install_numeric_wheel_filter(app):
    app.numeric_wheel_filter = NumericWheelFilter(app)
    app.installEventFilter(app.numeric_wheel_filter)
