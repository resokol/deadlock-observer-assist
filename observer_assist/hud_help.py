"""First-PC setup instructions available from the HUD Manager header."""

from PySide6.QtCore import Qt
from PySide6.QtGui import QTextOption
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QTextBrowser, QTextEdit, QVBoxLayout


SETUP_INSTRUCTIONS = """
<h2>Первый запуск на новом ПК</h2>
<p>Эта памятка доступна в кнопке «Помощь» в верхней части HUD Manager.</p>
<h3>1. Подготовьте игру</h3>
<p>Установите Steam и Deadlock. Запустите игру хотя бы один раз, затем полностью
закройте её. В HUD Manager версии 0.4.11 и новее при запуске игры кнопкой
«Запустить Deadlock» параметр <code>-condebug</code> добавляется автоматически:
он нужен для записи консольного лога.</p>
<h3>2. Проверьте пути загрузки модификаций</h3>
<p>Редактируйте файл только при закрытой игре. Сначала сохраните резервную копию
<code>game/citadel/gameinfo.gi</code> из папки установки Deadlock.</p>
<p>Внутри <code>FileSystem → SearchPaths</code> добавьте следующие три строки
<b>перед</b> существующими <code>Game citadel</code> и <code>Game core</code>:
сохраните все остальные записи и их порядок.</p>
<p style="font-family: monospace;">
Mod&nbsp;&nbsp; citadel<br>
Write&nbsp;&nbsp; citadel<br>
Game&nbsp;&nbsp; citadel/addons<br>
Game&nbsp;&nbsp; citadel<br>
Game&nbsp;&nbsp; core
</p>
<p>Последние две строки показаны как ориентир: они уже должны быть в файле,
не добавляйте их повторно. Не заменяйте весь блок этим примером.</p>
<p><b>Почему нужны все три строки:</b> если добавить только
<code>Game citadel/addons</code>, игра может выбрать <code>addons</code> как
<code>primarydir</code> и завершиться с ошибкой <code>FATAL user_keys_default</code>.
Явные <code>Mod citadel</code> и <code>Write citadel</code> сохраняют базовую
директорию игры и правильное место записи лога. После обновлений Deadlock пути
могут сброситься — при проблемах проверьте этот файл снова.</p>
<h3>3. Настройте HUD Manager</h3>
<p>Выберите в шапке режим <b>«HUD и JSON»</b>. В разделе <b>«Статистика»</b>
включите <b>«Читать данные из Deadlock (Panorama)»</b>. В разделе <b>«HUD»</b> выберите активный HUD
и включите <b>«Оверлей на рабочем столе»</b>.</p>
<p>Для выдачи позиций в POV Manager без графики выберите «Только JSON» и включите
чтение Panorama. При закрытой игре менеджер подготовит свой обычный пакет Panorama.
После сообщения о готовности можно запускать Deadlock из Steam или Deadlock Mod Manager
с параметром <code>-condebug</code>. Чужие пакеты не заменяются.</p>
<h3>4. Откройте матч</h3>
<p>Запустите Deadlock через HUD Manager. В настройках игры выберите оконный режим
без рамки, войдите в наблюдение за матчем и выберите героя. Для появления данных
может потребоваться несколько секунд.</p>
<h3>Если данные или оверлей не появились</h3>
<ul>
<li><b>Данные Panorama пустые:</b> убедитесь, что игра запущена через менеджер,
включены «Читать данные из Deadlock (Panorama)», открыт матч в режиме наблюдателя и выбран герой.
Проверьте запись консольного лога и строки SearchPaths, особенно после обновления
игры. Перед повторным редактированием полностью закройте Deadlock.</li>
<li><b>Данные есть, но оверлей не виден:</b> проверьте режим «HUD и JSON»,
активный HUD, флажок «Оверлей на рабочем столе» и выбранный монитор.
Игра должна работать в оконном режиме без рамки.</li>
</ul>
"""


SETUP_EN = """
<h2>First launch on a new PC</h2>
<h3>1. Prepare the game</h3>
<p>Install Steam and Deadlock. Launch Deadlock once, then close it completely.
When you use <b>Launch Deadlock</b>, HUD Manager adds <code>-condebug</code>
to the launch command so the game writes its console log.</p>
<h3>2. Check the mod search paths</h3>
<p>With the game closed, back up <code>game/citadel/gameinfo.gi</code> in
your Deadlock installation. Under <code>FileSystem → SearchPaths</code>,
insert the first three lines below immediately before the existing
<code>Game citadel</code> and <code>Game core</code> entries. Keep all other entries in order.</p>
<pre>Mod   citadel
Write citadel
Game  citadel/addons
Game  citadel
Game  core</pre>
<p>The last two lines show where to insert the new entries. They already exist.
Adding only <code>Game citadel/addons</code> can make the game select
<code>addons</code> as its <code>primarydir</code> and fail with
<code>FATAL user_keys_default</code>. The Mod and Write entries set the base and log directories.
Game updates may reset these paths.</p>
<h3>3. Set up HUD Manager</h3>
<p>Select <b>HUD and JSON</b>. Open <b>Statistics</b> and enable reading Deadlock
data from Panorama. In <b>HUD</b>, select the active package and enable the desktop overlay.</p>
<p>For POV Manager without graphics, select «JSON only» and enable Panorama.
With the game closed, the manager prepares its normal Panorama package.
Once ready, launch Deadlock from Steam or Deadlock Mod Manager with
<code>-condebug</code>. External packages are not overwritten.</p>
<h3>4. Open a match</h3>
<p>Launch Deadlock from the manager, select borderless windowed mode, spectate a match,
and select a hero. Data can take a few seconds to arrive.</p>
<h3>Troubleshooting</h3>
<p><b>No Panorama data.</b> Check the launch method, Panorama setting, spectator mode,
selected hero and console log. Recheck SearchPaths after a game update. Close Deadlock
before editing again.</p>
<p><b>Data is available but the overlay is hidden.</b> Check HUD and JSON mode, the active
package, the desktop overlay checkbox and its monitor, and borderless windowed mode.</p>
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
