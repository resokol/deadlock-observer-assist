"""Light and dark appearance for the standalone POV desk."""

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import QButtonGroup, QHBoxLayout, QLabel, QToolButton

from .hud_theme import COLORS, hud_palette, theme_icon


class PovDeskNotice(QLabel):
    def __init__(self):
        super().__init__()
        self.setObjectName('povNotice')
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setWordWrap(True)
        self.hide()

    def setText(self, text):
        super().setText(text)
        self.setVisible(bool(text))

    def clear(self):
        self.setText('')


class PovDeskTheme:
    def __init__(self, window, title_bar):
        self.window = window
        self.buttons = QButtonGroup(window)
        controls = QHBoxLayout()
        controls.setSpacing(3)
        for index, label in enumerate(('Светлая тема', 'Тёмная тема')):
            button = QToolButton()
            button.setAccessibleName(label)
            button.setToolTip(label)
            button.setCheckable(True)
            button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            button.setFixedSize(33, 30)
            button.setIconSize(QSize(18, 18))
            self.buttons.addButton(button, index)
            controls.addWidget(button)
        title_bar.addLayout(controls)
        self.buttons.idClicked.connect(self.set_theme)
        self.set_theme(int(window.settings.value('popDeskTheme', 'dark', type=str) != 'light'))

    def set_theme(self, index):
        theme = 'dark' if index == 1 else 'light'
        colors = COLORS[theme]
        shell, panel, field, border = (colors[name] for name in ('shell', 'panel', 'field', 'line'))
        ink, muted, accent, accent_ink, selected = (
            colors[name] for name in ('text', 'muted', 'primary', 'ink', 'active'))
        self.buttons.button(0).setIcon(theme_icon(theme, 'light'))
        self.buttons.button(1).setIcon(theme_icon(theme, 'dark'))
        self.buttons.button(index).setChecked(True)
        self.window.settings.setValue('popDeskTheme', theme)
        self.window.setPalette(hud_palette(theme, self.window.palette()))
        self.window.setStyleSheet(f'''
            QWidget {{ color: {ink}; font-family: "Segoe UI"; font-size: 13px; }}
            RosterDesk, QDialog {{ background: {shell}; }}
            QFrame#povPanel {{ background: {panel}; border: 1px solid {border}; border-radius: 9px; }}
            QLabel, QCheckBox {{ background: transparent; }}
            QLabel#title {{ font-size: 20px; font-weight: 650; }}
            QLabel#section {{ font-size: 15px; font-weight: 650; }}
            QLabel#confirmedCamera {{ background: {"#214436" if theme == "dark" else "#d7f0e2"};
                color: {"#d8f6df" if theme == "dark" else "#163f2e"}; font-size: 19px; font-weight: 650;
                padding: 8px 12px; border-radius: 5px; }}
            QLabel#amberTeam, QLabel#sapphireTeam {{ color: {accent}; font-size: 15px; font-weight: 650; }}
            QLabel#sapphireTeam {{ color: {"#7ddacb" if theme == "dark" else "#176354"}; }}
            QPushButton#playerSlot {{ text-align: left; }}
            QLabel#povStatus {{ color: {muted}; }}
            QLabel#povNotice {{
                background: {selected}; border-left: 2px solid {accent}; border-radius: 4px; padding: 6px 8px;
            }}
            QPushButton, QToolButton, QComboBox, QSpinBox, QLineEdit {{
                background: {field}; border: 1px solid {border}; border-radius: 5px; padding: 5px 9px; min-height: 19px;
            }}
            QPushButton:hover, QToolButton:hover {{ border-color: {accent}; }}
            QPushButton:focus, QToolButton:focus, QComboBox:focus, QSpinBox:focus, QLineEdit:focus {{
                border: 1px solid {accent};
            }}
            QPushButton:checked, QToolButton:checked {{ background: {selected}; border-color: {accent}; }}
            QPushButton#primary {{ background: {accent}; color: {accent_ink}; font-weight: 650; }}
            QPushButton:disabled, QPushButton#primary:disabled, QComboBox:disabled {{
                background: {field}; color: {muted}; border-color: {border};
            }}
            QTableWidget, QListWidget, QComboBox QAbstractItemView, QMenu {{
                background: {panel}; alternate-background-color: {field}; border: 1px solid {border};
                gridline-color: {border}; selection-background-color: {selected}; selection-color: {ink};
            }}
            QMenu::item:selected {{ background: {selected}; }}
            QHeaderView::section {{
                background: {field}; color: {muted}; border: 0; border-bottom: 1px solid {border}; padding: 8px;
            }}
        ''')
