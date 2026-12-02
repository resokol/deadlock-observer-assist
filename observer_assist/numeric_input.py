"""Scroll a settings page without accidentally changing its controls."""
from PySide6.QtCore import QEvent, QObject, QPointF
from PySide6.QtGui import QWheelEvent
from PySide6.QtWidgets import (
    QAbstractScrollArea, QAbstractSlider, QAbstractSpinBox, QApplication,
    QComboBox, QScrollBar, QWidget,
)


class NumericWheelFilter(QObject):
    def eventFilter(self, widget, event):
        if event.type() != QEvent.Type.Wheel or not isinstance(widget, QWidget):
            return False
        candidate = widget
        while candidate is not None and not isinstance(candidate, QAbstractScrollArea):
            if (isinstance(candidate, (QAbstractSpinBox, QComboBox)) or
                    isinstance(candidate, QAbstractSlider) and not isinstance(candidate, QScrollBar)):
                # Forward the same scrolling gesture to the enclosing page.
                # Scrollbars/list views remain scrollable in their own right.
                parent = candidate.parentWidget()
                while parent is not None and not isinstance(parent, QAbstractScrollArea):
                    parent = parent.parentWidget()
                if parent is not None:
                    viewport = parent.viewport()
                    local = viewport.mapFromGlobal(event.globalPosition().toPoint())
                    forwarded = QWheelEvent(QPointF(local), event.globalPosition(), event.pixelDelta(),
                                            event.angleDelta(), event.buttons(), event.modifiers(),
                                            event.phase(), event.inverted(), event.source())
                    QApplication.sendEvent(viewport, forwarded)
                event.accept()
                return True
            candidate = candidate.parentWidget()
        return False


def install_numeric_wheel_filter(app):
    existing = getattr(app, 'numeric_wheel_filter', None)
    if existing is not None:
        return existing
    app.numeric_wheel_filter = NumericWheelFilter(app)
    app.installEventFilter(app.numeric_wheel_filter)
    return app.numeric_wheel_filter
