import os
import sys
from time import monotonic

from PySide6.QtCore import QSettings, Qt
from PySide6.QtGui import QDesktopServices, QTextCursor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QListWidget, QPlainTextEdit, QPushButton

from observer_assist import hud_manager
from observer_assist.hud_manager import HudManager
from observer_assist.hud_packages import DEFAULT_ID
from observer_assist.panorama_hud_mode import PanoramaTelemetryServer


def test_installed_zip_opens_a_source_editor_that_applies_changes_and_flushes_on_close(monkeypatch, tmp_path):
    monkeypatch.setenv('QT_QPA_PLATFORM', os.environ.get('QT_QPA_PLATFORM', 'offscreen'))
    app = QApplication.instance() or QApplication([])
    settings = QSettings(str(tmp_path / 'settings.ini'), QSettings.Format.IniFormat)
    manager = HudManager(settings, hud_directory=tmp_path / 'installed')
    library = manager.hud_library
    packages = manager.hud_packages
    try:
        assert not library.edit_layout.isEnabled()
        archive = tmp_path / 'template.zip'
        packages.export_template(archive)
        assert library.install_package(archive)
        package_id = library.selector.currentData()
        packages.set_settings(package_id, {'leftColor': '#56d9c1'})
        before = packages.active()['revision']
        library.variants.setCurrentIndex(library.variants.findData('player'))
        assert library.edit_layout.isEnabled()
        library.edit_layout.click()
        dialog = manager._studio
        assert packages.get(package_id).name in dialog.windowTitle()
        aliases = []
        monkeypatch.setattr(library, 'edit_player_aliases', lambda: aliases.append(True), raising=False)
        nickname_button = next(button for button in dialog.findChildren(QPushButton) if button.text() == 'Эфирные ники…')
        assert nickname_button.isVisibleTo(dialog)
        nickname_button.click()
        assert aliases == [True]
        files = dialog.findChild(QListWidget)
        assert [files.item(index).text() for index in range(files.count())] == [
            'index.html', 'overlay.css', 'overlay.js', 'signals.js',
        ]

        html = dialog.findChild(QPlainTextEdit)
        replacement = '<main>Новая\u00a0версия HUD</main>'
        html.selectAll()
        html.insertPlainText(replacement)
        assert packages.active()['revision'] == before
        QTest.qWait(900)
        assert packages.active()['id'] == package_id
        assert packages.active()['revision'] != before
        assert packages.asset(package_id, 'index.html') == replacement.encode()
        assert packages.settings(package_id)['leftColor'] == '#56d9c1'

        visited = []
        monkeypatch.setattr(QDesktopServices, 'openUrl', lambda url: visited.append(url) or True)
        preview = next(button for button in dialog.findChildren(QPushButton) if button.text() == 'Предпросмотр')
        preview.click()
        assert visited[0].path() == '/hud/'
        assert visited[0].query() == f'package={package_id}&variant=player&preview=1'

        files.setCurrentRow(1)
        css = next(editor for editor in dialog.findChildren(QPlainTextEdit) if editor.isVisibleTo(dialog))
        css.selectAll()
        css.insertPlainText('main { color: #c3faee; }')
        library.selector.setCurrentIndex(library.selector.findData(DEFAULT_ID))
        assert dialog.close()
        assert manager._studio is None
        assert packages.active()['id'] == DEFAULT_ID
        assert packages.asset(package_id, 'overlay.css') == b'main { color: #c3faee; }'
    finally:
        manager.close()


def test_native_source_preview_selects_html_css_and_javascript_and_search_wraps(monkeypatch, tmp_path):
    monkeypatch.setenv('QT_QPA_PLATFORM', os.environ.get('QT_QPA_PLATFORM', 'offscreen'))
    if sys.platform.startswith('linux'):
        monkeypatch.setenv('QTWEBENGINE_DISABLE_SANDBOX', '1')
    monkeypatch.setattr(hud_manager, 'PanoramaTelemetryServer', lambda **options: PanoramaTelemetryServer(port=0, **options))
    app = QApplication.instance() or QApplication([])
    settings = QSettings(str(tmp_path / 'settings.ini'), QSettings.Format.IniFormat)
    manager = HudManager(settings, hud_directory=tmp_path / 'installed')
    library = manager.hud_library
    packages = manager.hud_packages

    def wait(read):
        limit = monotonic() + 5
        while not (value := read()) and monotonic() < limit:
            QTest.qWait(15)
        assert value
        return value

    try:
        archive = tmp_path / 'template.zip'
        packages.export_template(archive)
        assert library.install_package(archive)
        package_id = library.selector.currentData()
        html = '''<!doctype html><link rel="stylesheet" href="overlay.css">
<main id="root"><!-- 🟢 --><b id="label">Alpha 🟢 Alpha</b><b id="player-name"></b></main>
<script defer src="overlay.js"></script>'''
        css = 'main { pointer-events: none; }\n#label { color: red; }\n.generated { color: teal; }'
        script = '''const root = document.getElementById('root');
const generated = document.createElement('span');
generated.className = 'generated';
generated.textContent = 'Styled';
const scripted = document.createElement('span');
scripted.id = 'scripted';
scripted.textContent = 'Scripted';
root.append(generated, scripted);'''
        script += "\ndocument.getElementById('label').textContent = 'Alpha 🟢 Alpha';"
        script += """
const node = id => document.getElementById(id);
function write(target, value) { if (target.textContent !== value) target.textContent = value; }
const currentName = node('player-name');
const selected = { player: 'Demo' };
write(node('player-name'), selected.player);"""
        changes = {'index.html': html, 'overlay.css': css, 'overlay.js': script}
        packages.update_sources(package_id, {name: text.encode() for name, text in changes.items()},
                                expected_revision=packages.active(package_id)['revision'])
        library.edit_layout.click()
        dialog = manager._studio
        dialog.activateWindow()
        editor = dialog.pages.currentWidget()
        editor.setFocus()
        QTest.qWait(30)
        QTest.keyClick(editor, Qt.Key.Key_F, Qt.KeyboardModifier.ControlModifier)
        wait(lambda: dialog.search_bar.isVisibleTo(dialog))
        dialog.search.setText('alpha')
        first = editor.textCursor().selectionStart()
        assert editor.textCursor().selectedText() == 'Alpha'
        QTest.keyClick(dialog.search, Qt.Key.Key_Return)
        assert editor.textCursor().selectionStart() > first
        QTest.keyClick(dialog.search, Qt.Key.Key_Return)
        assert editor.textCursor().selectionStart() == first
        previous = next(button for button in dialog.search_bar.findChildren(QPushButton)
                        if button.accessibleName() == 'Предыдущее совпадение')
        previous.click()
        assert editor.textCursor().selectionStart() > first
        QTest.keyClick(dialog.search, Qt.Key.Key_Escape)
        assert dialog.search_bar.isHidden() and dialog.isVisible()

        assert dialog.preview_frame.view is None
        dialog.inspect_button.click()
        preview = dialog.preview_frame.view
        page = preview.page()

        def run_js(source):
            result = []
            page.runJavaScript('globalThis.previewDoc ??= () => document.querySelector("#overlay")?.contentDocument; '
                               + source, result.append)
            return wait(lambda: result)[0]

        wait(lambda: run_js('previewDoc()?.querySelector("#scripted") && '
                            'previewDoc().defaultView.getComputedStyle(previewDoc().querySelector("#label")).pointerEvents === "auto"'))
        assert abs(preview.width() * 9 - preview.height() * 16) < 16
        assert run_js('typeof globalThis.doaReadSourcePreview') == 'undefined'

        dialog.files.setCurrentRow(2)
        javascript = dialog.pages.currentWidget()
        javascript.setFocus()
        QTest.keyClick(javascript, Qt.Key.Key_F, Qt.KeyboardModifier.ControlModifier)
        wait(lambda: dialog.search_bar.isVisibleTo(dialog))
        dialog.search.setText('root')
        assert not dialog.preview_jumps['text'].isEnabled()
        assert 'однозначной записи' in dialog.preview_jumps['text'].toolTip()
        dialog.search.setText('player-name')
        assert javascript.textCursor().selectedText() == 'player-name'
        assert 'const currentName' in javascript.textCursor().block().text()
        assert dialog.preview_jumps['text'].isEnabled()
        dialog.preview_jumps['text'].click()
        assert javascript.textCursor().selectedText() == "write(node('player-name'), selected.player);"
        javascript.moveCursor(QTextCursor.MoveOperation.EndOfBlock)
        assert not javascript.textCursor().hasSelection()
        assert dialog.preview_jumps['text'].isEnabled()
        dialog._close_search()
        dialog.files.setCurrentRow(0)

        def event(selector, kind):
            run_js(f'''void previewDoc().querySelector({selector!r}).dispatchEvent(
                new MouseEvent({kind!r}, {{bubbles: true, cancelable: true}}))''')

        event('#label', 'pointermove')
        wait(lambda: dialog.preview_location.text() == 'index.html:2')
        assert '<b id="label">' in dialog.preview_snippet.text()
        assert editor.extraSelections()[0].cursor.selectedText() == '<b id="label">'
        event('#label', 'click')
        wait(lambda: editor.textCursor().selectedText() == '<b id="label">')
        dialog.preview_jumps['css'].click()
        assert dialog.files.currentItem().text() == 'overlay.css'
        assert dialog.pages.currentWidget().textCursor().selectedText() == '#label'
        dialog.preview_jumps['text'].click()
        assert dialog.files.currentItem().text() == 'overlay.js'
        assert dialog.pages.currentWidget().textCursor().selectedText() == (
            "document.getElementById('label').textContent = 'Alpha 🟢 Alpha';")
        event('.generated', 'click')
        wait(lambda: dialog.files.currentItem().text() == 'overlay.css')
        assert dialog.pages.currentWidget().textCursor().selectedText() == '.generated'
        event('#scripted', 'click')
        wait(lambda: dialog.files.currentItem().text() == 'overlay.js')
        assert dialog.pages.currentWidget().textCursor().selectedText() == ".id = 'scripted'"
        assert dialog.close()
    finally:
        manager.close()
