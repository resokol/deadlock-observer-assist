"""Operator controls for Deadlock's native spectator roaming speed."""
from .hud_switch import HudElementSwitch
from PySide6.QtWidgets import (
    QApplication, QGroupBox, QHBoxLayout, QLabel, QPushButton, QSpinBox,
    QVBoxLayout,
)

from .steam import OBSERVER_SPEED_CVAR, OBSERVER_SPEED_DEFAULT, OBSERVER_SPEED_MAX, OBSERVER_SPEED_MIN


class SpectatorCameraPanel(QGroupBox):
    def __init__(self, settings):
        tr = lambda source: QApplication.translate('HUD', source)
        super().__init__(tr('Свободная камера наблюдателя'))
        self.settings = settings
        layout = QVBoxLayout(self)
        self.enabled_box = HudElementSwitch(tr('Применять скорость при запуске Deadlock'))
        self.enabled_box.setChecked(settings.value('spectatorCamera/applyOnLaunch', False, type=bool))
        layout.addWidget(self.enabled_box)

        row = QHBoxLayout()
        label = QLabel(tr('Скорость полёта'))
        self.speed = QSpinBox()
        self.speed.setRange(OBSERVER_SPEED_MIN, OBSERVER_SPEED_MAX)
        self.speed.setSingleStep(50)
        self.speed.setValue(settings.value('spectatorCamera/speed', OBSERVER_SPEED_DEFAULT, type=int))
        label.setBuddy(self.speed)
        row.addWidget(label)
        row.addWidget(self.speed)
        row.addStretch()
        layout.addLayout(row)

        buttons = QHBoxLayout()
        self.copy_query = QPushButton(tr('Скопировать запрос скорости'))
        self.copy_value = QPushButton(tr('Скопировать команду скорости'))
        buttons.addWidget(self.copy_query)
        buttons.addWidget(self.copy_value)
        buttons.addStretch()
        layout.addLayout(buttons)
        description = QLabel(tr(
            'В игре откройте консоль (F7) и выполните запрос, чтобы записать исходную скорость. '
            'Команда скорости действует и в текущем матче. Deadlock сохраняет значение. '
            'Для восстановления введите ту же команду с исходным числом. По умолчанию — 600.'))
        description.setWordWrap(True)
        layout.addWidget(description)
        limitation = QLabel(tr(
            'Скорость меняет перемещение свободной камеры. Отдельная настройка сглаживания полёта '
            'для наблюдателя на публичном сервере не подтверждена.'))
        limitation.setWordWrap(True)
        layout.addWidget(limitation)

        self.speed.valueChanged.connect(lambda value: settings.setValue('spectatorCamera/speed', value))
        self.enabled_box.toggled.connect(lambda checked: settings.setValue('spectatorCamera/applyOnLaunch', checked))
        self.copy_query.clicked.connect(lambda: QApplication.clipboard().setText(OBSERVER_SPEED_CVAR))
        self.copy_value.clicked.connect(self._copy_speed)

    def _copy_speed(self):
        QApplication.clipboard().setText(f'{OBSERVER_SPEED_CVAR} {self.speed.value()}')

    def launch_speed(self):
        return self.speed.value() if self.enabled_box.isChecked() else None
