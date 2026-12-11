"""HUD broadcast desk palette. Stat and POV keep their own existing theme."""

from PySide6.QtGui import QColor, QPalette


COLORS = {
    'dark': {
        'shell': '#121511', 'panel': '#1c201b', 'field': '#161a15', 'hover': '#30352c',
        'head': '#23281f', 'row': '#1a1e19', 'line': '#343a30', 'text': '#f4f0e2',
        'muted': '#c6c9bb', 'quiet': '#a5aa9c', 'accent': '#f5b868', 'primary': '#f0b568',
        'ink': '#241d14', 'active': '#3d3323', 'sapphire': '#81c6ed', 'error': '#ff9b91',
    },
    'light': {
        'shell': '#f8fafb', 'panel': '#ffffff', 'field': '#f3f7f8', 'hover': '#e6eff1',
        'head': '#eaf1f3', 'row': '#f4f8f9', 'line': '#c9d7dc', 'text': '#243027',
        'muted': '#425965', 'quiet': '#526a76', 'accent': '#176354', 'primary': '#216d5d',
        'ink': '#ffffff', 'active': '#daeee7', 'sapphire': '#245c87', 'error': '#a22420',
    },
}


def desk_stylesheet(theme):
    from .hud_theme import control_arrows
    return (_STYLE % COLORS[theme]) + control_arrows(theme)


def desk_palette(theme, base):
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


_STYLE = '''
QWidget { color: %(text)s; font: 10pt "Segoe UI"; }
QWidget#manager, QDialog, QWizard, QWizardPage, QWidget#workspace, QScrollArea#workspace, QWidget#scrollContent, QScrollArea { background: %(shell)s; }
QWidget#header { background: %(panel)s; border: 1px solid %(line)s; border-radius: 5px; }
QWidget#rail { background: %(panel)s; border: 1px solid %(line)s; border-radius: 5px; }
QWidget#modeSwitch, QWidget#themeSwitch { background: %(field)s; border: 1px solid %(line)s; border-radius: 7px; }
QLabel#workspaceHeading { font-size: 21pt; font-weight: 700; padding: 2px 0 8px 0; }
QLabel#subheading { font-size: 14pt; font-weight: 650; }
QLabel#imageWell { border: 1px solid %(line)s; border-radius: 5px; background: %(field)s; }
QLabel#formError { color: %(error)s; }
QLabel#headerMatchId { color: %(sapphire)s; font-weight: 650; }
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
QPushButton#section { text-align: left; padding: 10px 12px; min-height: 22px; border-radius: 5px; }
QPushButton#quickAction { color: %(ink)s; background: %(primary)s; border: 1px solid %(primary)s; font-weight: 650; padding: 10px 11px; }
QPushButton#quickAction:hover { border-color: %(text)s; }
QPushButton#quickAction:disabled { color: %(quiet)s; background: %(field)s; border-color: %(line)s; }
QPushButton#seriesCard { padding: 12px; min-height: 48px; text-align: left; }
QPushButton#swissCard { padding: 4px 7px; min-height: 36px; text-align: left; }
QLabel#quickStep { background: %(panel)s; border: 1px solid %(line)s; border-radius: 4px; padding: 9px 12px; color: %(muted)s; }
QLabel#quickStep[current="true"] { color: %(accent)s; border-color: %(accent)s; background: %(active)s; }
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
QTableWidget#directoryTable { padding: 0; border-radius: 5px; alternate-background-color: %(row)s; gridline-color: %(line)s; }
QTableWidget#directoryTable::item { padding: 8px 12px; border-bottom: 1px solid %(line)s; }
QTableWidget#directoryTable::item:selected { background: %(active)s; color: %(text)s; }
QListWidget#hudCards { padding: 8px; background: %(shell)s; border: 0; }
QListWidget#hudCards::item { border: 1px solid %(line)s; background: %(panel)s; border-radius: 7px; padding: 8px; }
QListWidget#hudCards::item:selected { background: %(active)s; color: %(accent)s; border-color: %(accent)s; }
QListWidget#hudCards::item:hover:!selected { background: %(hover)s; }
QTabWidget#workspaceTabs::pane { border: 1px solid %(line)s; border-radius: 5px; }
QTabBar::tab { padding: 10px 16px; background: %(panel)s; color: %(muted)s; border-bottom: 2px solid transparent; }
QTabBar::tab:selected { color: %(accent)s; border-bottom-color: %(accent)s; }
QGroupBox#teamAmber { border-color: %(accent)s; }
QGroupBox#teamSapphire { border-color: %(sapphire)s; }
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
QHeaderView { padding: 0; border: 0; background: %(head)s; }
QHeaderView::section { background: %(head)s; color: %(text)s; border: 0; padding: 8px 12px; font-weight: 650; }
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


def desk_nav_icon(theme,key):
    from PySide6.QtCore import QPointF, QRectF, Qt
    from PySide6.QtGui import QIcon,QPainter,QPainterPath,QPen,QPixmap
    colors=COLORS[theme];icon=QIcon()
    for state,shade in ((QIcon.State.Off,'muted'),(QIcon.State.On,'accent')):
        pix=QPixmap(40,40);pix.fill(Qt.GlobalColor.transparent);pix.setDevicePixelRatio(2)
        painter=QPainter(pix);painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        pen=QPen(QColor(colors['ink' if key=='quick' else shade]));pen.setWidthF(1.25)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap);pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin);painter.setPen(pen)
        def line(*coords):
            path=QPainterPath(QPointF(*coords[0]))
            for x,y in coords[1:]:path.lineTo(x,y)
            painter.drawPath(path)
        def rect(x,y,w,h,r=1):
            painter.drawRoundedRect(QRectF(x,y,w,h),r,r)
        def circle(x,y,r):
            painter.drawEllipse(QPointF(x,y),r,r)
        if key=='quick':
            line((11,2),(5,10),(10,10),(8,18),(16,8),(11,8),(11,2))
        elif key=='hud':
            rect(2,3,16,11);line((10,14),(10,17));line((6,17),(14,17))
        elif key=='teams':
            circle(7,6,2.5);circle(14,7,2)
            line((2,16),(2,14),(4,11),(10,11),(12,14),(12,16),(2,16))
            line((14,11),(17,12),(18,15),(18,16),(14,16))
        elif key=='players':
            circle(10,6,3.2);line((3,17),(3,15),(6,11),(14,11),(17,15),(17,17))
        elif key=='calendar':
            rect(3,4,14,13);line((3,8),(17,8));line((7,2),(7,6));line((13,2),(13,6))
            line((6,11),(9,11));line((6,14),(12,14))
        elif key=='tournament':
            line((3,3),(7,3),(7,8),(12,8),(12,10),(17,10))
            line((3,7),(7,7),(7,8));line((3,13),(7,13),(7,12),(12,12),(12,10));line((3,17),(7,17),(7,12))
        elif key=='data':
            circle(10,10,2);line((3,7),(3,13));line((17,7),(17,13));line((6,4),(6,7));line((14,4),(14,7));line((6,13),(6,16));line((14,13),(14,16))
        elif key=='graphics':
            rect(3,3,14,14);line((3,8),(17,8));line((9,8),(9,17))
        else:
            line((3,5),(17,5));line((3,10),(17,10));line((3,15),(17,15))
            circle(7,5,1.5);circle(13,10,1.5);circle(8,15,1.5)
        painter.end();icon.addPixmap(pix,QIcon.Mode.Normal,state)
    return icon
