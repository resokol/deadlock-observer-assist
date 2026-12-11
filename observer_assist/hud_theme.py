"""Light and dark styles for the HUD Manager workspace."""

from math import cos, sin, tau
from pathlib import Path

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPalette, QPen, QPixmap


COLORS = {
    'dark': {
        'shell': '#161819', 'panel': '#222425', 'field': '#191b1c', 'hover': '#363532',
        'head': '#2a2b2a', 'row': '#202222', 'line': '#454641', 'text': '#f5f2e8',
        'muted': '#c1beb4', 'quiet': '#a6a69e', 'accent': '#f2bf6a', 'primary': '#ebbb69',
        'ink': '#282219', 'active': '#463926',
    },
    'light': {
        'shell': '#f8fafb', 'panel': '#ffffff', 'field': '#f3f7f8', 'hover': '#e6eff1',
        'head': '#eaf1f3', 'row': '#f4f8f9', 'line': '#c9d7dc', 'text': '#182834',
        'muted': '#425965', 'quiet': '#526a76', 'accent': '#176354', 'primary': '#216d5d',
        'ink': '#ffffff', 'active': '#daeee7',
    },
}


def control_arrows(theme):
    root=Path(__file__).with_name('assets').as_posix()
    down=f'{root}/control-down-{theme}.svg'
    up=f'{root}/control-up-{theme}.svg'
    return f'''
QComboBox {{ padding-right: 28px; min-height: 20px; }}
QComboBox::drop-down {{ subcontrol-origin: padding; subcontrol-position: top right; width: 25px; border-left: 1px solid {COLORS[theme]['line']}; }}
QComboBox::down-arrow {{ image: url("{down}"); width: 16px; height: 16px; }}
QSpinBox, QDoubleSpinBox {{ padding-right: 25px; }}
QSpinBox::up-button, QDoubleSpinBox::up-button {{ subcontrol-origin: border; subcontrol-position: top right; width: 24px; border: none; }}
QSpinBox::down-button, QDoubleSpinBox::down-button {{ subcontrol-origin: border; subcontrol-position: bottom right; width: 24px; border: none; }}
QSpinBox::up-arrow, QDoubleSpinBox::up-arrow {{ image: url("{up}"); width: 14px; height: 14px; }}
QSpinBox::down-arrow, QDoubleSpinBox::down-arrow {{ image: url("{down}"); width: 14px; height: 14px; }}
QHeaderView::up-arrow {{ image: url("{up}"); width: 14px; height: 14px; }}
QHeaderView::down-arrow {{ image: url("{down}"); width: 14px; height: 14px; }}
'''


def hud_stylesheet(theme):
    return (_STYLE % COLORS[theme]) + control_arrows(theme)


def hud_palette(theme, base):
    colors = COLORS[theme]
    palette = QPalette(base)
    roles = QPalette.ColorRole
    for role, color in (
        (roles.Window, 'shell'), (roles.Base, 'field'), (roles.AlternateBase, 'row'),
        (roles.Button, 'panel'), (roles.Text, 'text'), (roles.WindowText, 'text'),
        (roles.ButtonText, 'text'), (roles.PlaceholderText, 'quiet'),
        (roles.Highlight, 'active'), (roles.HighlightedText, 'text'),
    ):
        palette.setColor(role, QColor(colors[color]))
    for role in (roles.Text, roles.WindowText, roles.ButtonText):
        palette.setColor(QPalette.ColorGroup.Disabled, role, QColor(colors['quiet']))
    return palette


def theme_icon(theme, symbol):
    colors = COLORS[theme]
    icon = QIcon()
    for state, color in ((QIcon.State.Off, colors['muted']), (QIcon.State.On, colors['accent'])):
        pen = QPen(QColor(color))
        pen.setWidthF(1.3)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        pixmap = QPixmap(36, 36)
        pixmap.fill(Qt.GlobalColor.transparent)
        pixmap.setDevicePixelRatio(2)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(pen)
        if symbol == 'light':
            painter.drawEllipse(QPointF(9, 9), 3.3, 3.3)
            for ray in range(8):
                angle = tau * ray / 8
                painter.drawLine(QPointF(9 + 5.2 * cos(angle), 9 + 5.2 * sin(angle)),
                                 QPointF(9 + 7.3 * cos(angle), 9 + 7.3 * sin(angle)))
        else:
            path = QPainterPath(QPointF(8.3, 2.1))
            path.cubicTo(4.4, 2.4, 2.1, 5.2, 2.1, 9)
            path.cubicTo(2.1, 12.8, 5.2, 15.9, 9, 15.9)
            path.cubicTo(12.6, 15.9, 15.2, 13.4, 15.9, 10.2)
            path.cubicTo(10.7, 11.5, 6.8, 7.8, 8.3, 2.1)
            painter.drawPath(path)
        painter.end()
        icon.addPixmap(pixmap, QIcon.Mode.Normal, state)
    return icon


_STYLE = '''
QWidget { color: %(text)s; font: 10pt "Segoe UI"; }
QWidget#manager, QDialog, QWidget#workspace, QScrollArea#workspace { background: %(shell)s; }
QWidget#header { background: %(panel)s; border: 1px solid %(line)s; border-radius: 9px; }
QWidget#rail { background: %(panel)s; border: 1px solid %(line)s; border-radius: 9px; }
QWidget#modeSwitch, QWidget#themeSwitch { background: %(field)s; border: 1px solid %(line)s; border-radius: 7px; }
QLabel#workspaceHeading { font-size: 19pt; font-weight: 650; }
QLabel#operatorMatchId { font-size: 15pt; font-weight: 650; color: %(accent)s; }
QLabel#appName { font-size: 13pt; font-weight: 700; }
QLabel#appVersion, QLabel#subtle { color: %(muted)s; }
QPushButton, QToolButton {
    background: %(panel)s; border: 1px solid %(line)s; border-radius: 6px; padding: 7px 10px;
}
QPushButton:hover, QToolButton:hover { background: %(hover)s; }
QPushButton:focus, QToolButton:focus { border-color: %(accent)s; }
QPushButton:disabled, QToolButton:disabled { color: %(quiet)s; background: %(field)s; }
QPushButton#seriesPlus, QPushButton#seriesMinus { font-size: 15pt; padding: 1px 3px; font-weight: 650; }
QPushButton#primary {
    background: %(primary)s; color: %(ink)s; border-color: %(primary)s; font-weight: 650;
}
QPushButton#primary:focus { border-color: %(text)s; }
QPushButton#primary:disabled { color: %(quiet)s; background: %(field)s; border-color: %(line)s; }
QPushButton#section { text-align: left; padding: 10px 12px; }
QPushButton#section, QPushButton#modeChoice, QPushButton#themeChoice {
    background: transparent; border: 1px solid transparent; color: %(muted)s;
}
QPushButton#modeChoice { padding: 5px 8px; }
QPushButton#themeChoice { padding: 4px; }
QPushButton#section:hover, QPushButton#modeChoice:hover, QPushButton#themeChoice:hover { background: %(hover)s; }
QPushButton#section:checked, QPushButton#modeChoice:checked, QPushButton#themeChoice:checked {
    background: %(active)s; color: %(accent)s; border-color: %(line)s; font-weight: 650;
}
QPushButton#section:focus, QPushButton#modeChoice:focus, QPushButton#themeChoice:focus { border-color: %(accent)s; }
QCheckBox { spacing: 8px; }
QCheckBox:disabled { color: %(quiet)s; }
QCheckBox::indicator { width: 14px; height: 14px; }
QCheckBox::indicator:unchecked { border: 1px solid %(quiet)s; border-radius: 3px; background: %(field)s; }
QLineEdit, QSpinBox, QComboBox, QPlainTextEdit, QTextEdit, QAbstractItemView {
    padding: 5px 7px; background: %(field)s; border: 1px solid %(line)s; border-radius: 5px;
    selection-background-color: %(active)s; selection-color: %(text)s;
}
QLineEdit:focus, QSpinBox:focus, QComboBox:focus { border-color: %(accent)s; }
QGroupBox {
    background: %(panel)s; font-weight: 650; margin-top: 14px; padding-top: 13px;
    border: 1px solid %(line)s; border-radius: 8px;
}
QGroupBox::title {
    background: %(panel)s; subcontrol-origin: margin; subcontrol-position: top left; left: 10px; padding: 0 5px;
}
QHeaderView::section { background: %(head)s; color: %(text)s; border: 0; padding: 6px; }
QMenu { background: %(panel)s; border: 1px solid %(line)s; padding: 4px; }
QMenu::item { padding: 6px 16px; }
QMenu::item:selected { background: %(active)s; color: %(accent)s; }
QMenu::item:disabled { color: %(quiet)s; }
QScrollBar { background: %(field)s; }
QScrollBar:vertical { width: 10px; }
QScrollBar:horizontal { height: 10px; }
QScrollBar::handle { background: %(quiet)s; border-radius: 4px; min-width: 22px; min-height: 22px; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }
'''
