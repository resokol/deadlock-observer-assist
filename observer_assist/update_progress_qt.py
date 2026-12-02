"""Shared modeless update progress for the HUD and POV managers."""
from PySide6.QtCore import Signal, Slot
from PySide6.QtWidgets import QDialog, QLabel, QProgressBar, QVBoxLayout

from .i18n_qt import ui_text
from .release_update import PROGRESS_STAGES, progress_amount


class UpdateProgress(QDialog):
    changed = Signal(str, int, int)

    def __init__(self, parent):
        super().__init__(parent)
        self.setMinimumWidth(420)
        self.label = QLabel(self)
        self.detail = QLabel(self)
        self.bar = QProgressBar(self)
        layout = QVBoxLayout(self)
        layout.addWidget(self.label)
        layout.addWidget(self.detail)
        layout.addWidget(self.bar)
        self.changed.connect(self.render)

    def begin(self, stage, total=0):
        self.setWindowTitle(ui_text(self, 'Обновления'))
        self.render(stage, 0, total)
        self.show()

    @Slot(str, int, int)
    def render(self, stage, done, total):
        self.label.setText(ui_text(self, PROGRESS_STAGES[stage]))
        self.detail.setText(progress_amount(done, total))
        self.detail.setVisible(bool(total))
        self.bar.setRange(0, 100 if total else 0)
        if total:
            self.bar.setValue(100 * done // total)
