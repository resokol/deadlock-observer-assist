"""Two-team operator board. Keep HUD order separate from the chosen vMix order."""

from PySide6.QtCore import Qt, Signal

from .i18n_qt import ui_text
from PySide6.QtWidgets import QGridLayout, QLabel, QPushButton, QWidget


class LineupBoard(QWidget):
    changed = Signal()

    def __init__(self, parent):
        super().__init__(parent)
        self.identity = None
        self.original = ()
        self.order = ()
        self.first = None
        self.busy = False
        self.observed_name = None
        self.heroes = {}
        layout = QGridLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.on_air = QLabel()
        self.on_air.setTextFormat(Qt.TextFormat.PlainText)
        self.on_air.setObjectName('confirmedCamera')
        self.on_air.setMaximumHeight(55)
        self.on_air.setWordWrap(True)
        self.on_air.hide()
        layout.addWidget(self.on_air, 0, 0, 1, 2)
        self.slots = []
        for column, team in enumerate(('Amber', 'Sapphire')):
            heading = QLabel(team)
            heading.setObjectName('amberTeam' if column == 0 else 'sapphireTeam')
            heading.setMaximumHeight(32)
            layout.addWidget(heading, 1, column)
            for position in range(6):
                index = len(self.slots)
                button = QPushButton()
                button.setObjectName('playerSlot')
                button.setMinimumHeight(36)
                button.setCheckable(True)
                button.clicked.connect(lambda _, slot=index: self.select(slot))
                self.slots.append(button)
                layout.addWidget(button, position + 2, column)
        self.reset = QPushButton('Исходный порядок')
        self.reset.clicked.connect(self.restore)
        layout.addWidget(self.reset, 8, 0, 1, 2)
        layout.setRowStretch(10, 1)
        self.draw()

    def update_source(self, identity, names):
        names = tuple(names)
        if (identity, names) == (self.identity, self.original):
            return
        carry = (self.identity is not None and self.identity[0] == identity[0]
                 and not self.identity[1] and identity[2] == 'live'
                 and len(names) == len(set(names)) == 12 and set(names) == set(self.original)
                 and self.order != self.original)
        self.identity, self.original = identity, names
        if not carry:
            self.order = names
        self.first = None
        self.draw()

    def set_observed(self, name, roster):
        heroes = {player['name']: player.get('hero', '') for team in (roster or {}).get('teams', [])
                  for player in team.get('players', [])}
        if name == self.observed_name and heroes == self.heroes:
            return
        self.observed_name, self.heroes = name, heroes
        self.on_air.setText(ui_text(self, 'В кадре: {name}', name=name) if name else '')
        self.on_air.setVisible(bool(name))
        self.draw()

    def set_busy(self, busy):
        if self.busy != busy:
            self.busy = busy
            self.first = None
            self.draw()

    def select(self, index):
        if self.busy or index >= len(self.order) or not self.order[index]:
            return
        previous = self.first
        if previous is None:
            self.first = index
        else:
            self.first = None
            names = list(self.order)
            names[index], names[previous] = names[previous], names[index]
            self.order = tuple(names)
        self.draw()
        if previous is not None and previous != index:
            self.changed.emit()

    def restore(self):
        if not self.busy:
            self.order = self.original
            self.first = None
            self.draw()
            self.changed.emit()

    def draw(self):
        for index, button in enumerate(self.slots):
            name = self.order[index] if index < len(self.order) else ''
            label = name or '—'
            if self.heroes.get(name):
                label += '  ·  ' + self.heroes[name]
            button.setText(f'{index + 1:02}   {label.replace("&", "&&")}')
            button.setToolTip(label)
            button.setEnabled(bool(name) and not self.busy)
            button.setChecked(index == self.first)
        self.reset.setEnabled(self.order != self.original and not self.busy)
