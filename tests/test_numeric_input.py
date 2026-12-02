from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtWidgets import QApplication, QComboBox, QSpinBox, QScrollArea, QWidget, QVBoxLayout, QSlider

from observer_assist.numeric_input import install_numeric_wheel_filter


def test_wheel_keeps_settings_unchanged_and_scrolls_container():
    app = QApplication.instance() or QApplication([])
    filter_object = install_numeric_wheel_filter(app)
    area = QScrollArea()
    page = QWidget()
    layout = QVBoxLayout(page)
    combo = QComboBox()
    combo.addItems(['first', 'second', 'third'])
    combo.setCurrentIndex(1)
    spin = QSpinBox()
    spin.setValue(25)
    slider = QSlider(Qt.Orientation.Horizontal)
    slider.setValue(30)
    for widget in (combo, spin, slider):
        layout.addWidget(widget)
    page.setMinimumHeight(1000)
    area.setWidget(page)
    area.resize(240, 150)
    area.show()
    app.processEvents()
    try:
        for widget, value in ((combo, 1), (spin, 25), (slider, 30)):
            area.verticalScrollBar().setValue(0)
            local = widget.rect().center()
            global_position = widget.mapToGlobal(local)
            event = QWheelEvent(QPointF(local), QPointF(global_position), QPoint(), QPoint(0, -120),
                                Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
                                Qt.ScrollPhase.NoScrollPhase, False)
            QApplication.sendEvent(widget, event)
            assert (widget.currentIndex() if isinstance(widget, QComboBox) else widget.value()) == value
            assert area.verticalScrollBar().value() > 0
    finally:
        area.close()
        app.removeEventFilter(filter_object or app.numeric_wheel_filter)
