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
В игре HUD показывает данные открытого матча. Кнопка «Открыть HUD оверлей» открывает
одно отдельное окно захвата для OBS поверх остальных окон. Флажок «Оверлей на рабочем столе»
включает HUD на выбранном мониторе. В OBS используйте «Захват экрана» этого монитора.
«Захват игры» захватывает только игру. Чтобы HUD не дублировался, используйте один источник.
Окно захвата не перехватывает мышь и клавиатуру. Если HUD пуст, проверьте данные Panorama на вкладке «Данные»,
активный HUD, экран оверлея и оконный режим без рамки.</p>
<h3>Запуск через Deadlock Mod Manager</h3>
<p>Добавьте <code>HUD-Player-Positions-and-Stats-r15.vpk</code> из папки <code>ModManager</code>
установленного HUD Manager в активный профиль модов и включите его. Оставьте одну версию мода данных.
Если другой мод заменяет те же панели Panorama, поставьте мод данных выше в порядке загрузки.
В параметрах запуска игры включите <code>-condebug</code>, затем запустите Deadlock из Mod Manager.
До запуска игры выберите режим в HUD Manager. В режиме «HUD и JSON» менеджер подготавливает выбранные игровые панели для активного профиля. При смене режима перезапустите игру, чтобы Panorama загрузила соответствующие ресурсы. HUD Manager читает <code>game/citadel/console.log</code> при обоих способах запуска.</p>
<p>При запуске из HUD Manager параметр <code>-condebug</code> и путь загрузки
в <code>gameinfo.gi</code> применяются автоматически. Для внешнего запуска пути SearchPaths задаёт Mod Manager.</p>
<h3>Памятка: строки в gameinfo.gi</h3>
<p>Если требуется проверить ручную настройку, полностью закройте игру, сделайте резервную
копию файла <code>game/citadel/gameinfo.gi</code>. Внутри <code>FileSystem → SearchPaths</code>
добавьте недостающие первые три строки перед существующими <code>Game citadel</code> и
<code>Game core</code>. Не дублируйте строки и не меняйте остальные записи:</p>
<pre>Mod   citadel
Write citadel
Game  citadel/addons
Game  citadel
Game  core</pre>
<p>Последние две строки уже есть в файле; они показаны только для ориентира.
Без Mod и Write игра может выбрать addons как primarydir и завершиться с ошибкой
FATAL user_keys_default. После обновления Deadlock проверьте пути повторно.
При штатном запуске через HUD Manager или Mod Manager вручную менять файл не нужно.</p>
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
The desktop preview switches to real match data when the game window opens.
Open HUD overlay opens one independent, always-on-top, click-through OBS capture window. Desktop overlay shows the HUD on the selected monitor.
Use Display Capture in OBS for that monitor. Game Capture only captures the game. Use one HUD source to avoid showing it twice.
If the HUD is blank, check Panorama data, the active HUD, monitor and borderless windowed mode.</p>
<h3>External launch with Deadlock Mod Manager</h3>
<p>Import <code>HUD-Player-Positions-and-Stats-r15.vpk</code> from your HUD Manager installation's
<code>ModManager</code> folder, enable it in the active profile and keep one version of the data mod.
Give it priority over mods replacing the same Panorama layouts. Enable <code>-condebug</code> in
game launch options before starting Deadlock. HUD Manager reads <code>game/citadel/console.log</code>. Select the HUD Manager mode before starting the game. HUD and JSON prepares the selected native HUD for the active mod profile. Restart the game after changing modes to load the new native resources.</p>
<p>Launching from HUD Manager automatically supplies <code>-condebug</code> and the temporary
<code>gameinfo.gi</code> search path. Mod Manager handles its profiles' SearchPaths on external launches.</p>
<h3>Reference: gameinfo.gi entries</h3>
<p>For manual troubleshooting, close the game completely and back up
<code>game/citadel/gameinfo.gi</code>. In <code>FileSystem → SearchPaths</code>,
add the missing first three lines before the existing Game citadel and Game core entries.
Keep other entries unchanged and do not duplicate existing lines.</p>
<pre>Mod   citadel
Write citadel
Game  citadel/addons
Game  citadel
Game  core</pre>
<p>The last two lines are already in the file. Without Mod and Write, the game may
choose addons as primarydir and fail with FATAL user_keys_default. Recheck the paths
after game updates. Manual edits are not needed for the normal HUD Manager or Mod Manager launch.</p>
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
