"""First-PC setup instructions available from the HUD Manager header."""

from PySide6.QtCore import Qt
from PySide6.QtGui import QTextOption
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QTextBrowser, QTextEdit, QVBoxLayout


SETUP_INSTRUCTIONS = """
<h2>Запуск и данные матча</h2>
<p>На новом компьютере установите Steam и Deadlock, один раз запустите игру и закройте её.</p>
<p>Выберите режим в шапке HUD Manager и откройте матч наблюдателем.</p>
<h3>Только JSON</h3>
<p>Кнопка «Запустить Deadlock» подключает временный пакет данных. Миникарта и игровые панели сохраняют штатный вид.
В разделе «Данные» включите доступ по локальной сети и скопируйте отдельные ссылки для POV Manager и Stat Manager.</p>
<h3>HUD и JSON</h3>
<p>В разделе HUD выберите оформление, монитор и «Оверлей на рабочем столе». Для оверлея игра должна
работать в оконном режиме без рамки. При запуске из HUD Manager на время игры подключается
<code>pak88_dir.vpk</code> с выбранными настройками миникарты. До запуска виден предпросмотр.
В игре HUD показывает данные открытого матча.</p>
<h3>Запуск через Deadlock Mod Manager</h3>
<p>Добавьте <code>HUD-Player-Positions-and-Stats-r7.vpk</code> из папки <code>ModManager</code>
установленного HUD Manager в активный профиль модов и включите его. Оставьте одну версию мода данных.
Если другой мод заменяет те же панели Panorama, поставьте мод данных выше в порядке загрузки.
В параметрах запуска игры включите <code>-condebug</code>, затем запустите Deadlock из Mod Manager.
До запуска игры выберите режим в HUD Manager. В режиме «HUD и JSON» менеджер подготавливает выбранные игровые панели для активного профиля. При смене режима перезапустите игру, чтобы Panorama загрузила соответствующие ресурсы. HUD Manager читает <code>game/citadel/console.log</code> при обоих способах запуска.</p>
<p>При запуске из HUD Manager параметр <code>-condebug</code> и путь загрузки
в <code>gameinfo.gi</code> применяются автоматически. Для внешнего запуска пути SearchPaths задаёт Mod Manager.</p>
"""

SETUP_EN = """
<h2>Game launch and match data</h2>
<p>On a new PC, install Steam and Deadlock, start the game once, then close it.</p>
<p>Select a mode in HUD Manager and open a match as a spectator.</p>
<h3>JSON only</h3>
<p>Launch Deadlock attaches a temporary data-only package and preserves the in-game minimap and panels.
Enable LAN access under Data and copy the individual URLs for POV Manager and Stat Manager.</p>
<h3>HUD and JSON</h3>
<p>Select a HUD, a monitor and the desktop overlay. Use borderless windowed mode for Deadlock.
A managed launch mounts <code>pak88_dir.vpk</code> with your selected minimap options until the game exits.
The desktop preview switches to real match data when the game window opens.</p>
<h3>External launch with Deadlock Mod Manager</h3>
<p>Import <code>HUD-Player-Positions-and-Stats-r7.vpk</code> from your HUD Manager installation's
<code>ModManager</code> folder, enable it in the active profile and keep one version of the data mod.
Give it priority over mods replacing the same Panorama layouts. Enable <code>-condebug</code> in
game launch options before starting Deadlock. HUD Manager reads <code>game/citadel/console.log</code>. Select the HUD Manager mode before starting the game. HUD and JSON prepares the selected native HUD for the active mod profile. Restart the game after changing modes to load the new native resources.</p>
<p>Launching from HUD Manager automatically supplies <code>-condebug</code> and the temporary
<code>gameinfo.gi</code> search path. Mod Manager handles its profiles' SearchPaths on external launches.</p>
"""


class SetupHelpDialog(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle('Помощь — первый запуск HUD Manager')
        self.setAccessibleName('Инструкция по первому запуску HUD Manager')
        self.setModal(False)
        self.resize(600, 560)
        self.setMinimumSize(360, 300)

        layout = QVBoxLayout(self)
        self.instructions = QTextBrowser(self)
        self.instructions.setAccessibleName('Инструкция по настройке на новом ПК')
        self.instructions.setOpenExternalLinks(False)
        self.instructions.setLineWrapMode(QTextEdit.LineWrapMode.WidgetWidth)
        self.instructions.setWordWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        self.instructions.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse | Qt.TextInteractionFlag.TextSelectableByKeyboard)
        self.instructions.setHtml(SETUP_INSTRUCTIONS)
        layout.addWidget(self.instructions, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, self)
        buttons.button(QDialogButtonBox.StandardButton.Close).setText('Закрыть')
        buttons.rejected.connect(self.close)
        layout.addWidget(buttons)

    def set_language(self, language):
        self.instructions.setHtml(SETUP_EN if language == 'en' else SETUP_INSTRUCTIONS)
