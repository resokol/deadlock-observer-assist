"""Native Qt integration smoke. Add the HUD sources and native-hud to PYTHONPATH."""
from functools import partial
import json
import os
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication
from observer_assist.hud_manager import HudManager, PanoramaTelemetryServer
from observer_assist import steam
import hud_controls


class NativeGraphicsTest(unittest.TestCase):
    def test_native_manager_controls(self):
        app = QApplication.instance() or QApplication([])
        actions = []
        state = {'enabled': False, 'activeSlot': None, 'error': None, 'base': False,
                 'displayId': 'primary', 'refreshSequence': 0, 'raiseSequence': 0,
                 'displays': [{'id': '11', 'label': 'Второй экран'}]}

        class Command(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                self.server.authorized = self.headers.get('Authorization') == 'Bearer test-token'
                command = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                action = command['action']
                actions.append(action)
                if action == 'enable':
                    state['enabled'] = True
                if action == 'toggle':
                    state['activeSlot'] = command['value']
                if action == 'monitor':
                    state['displayId'] = command['value']
                if action == 'refresh':
                    state['refreshSequence'] += 1
                self.send_response(200)
                self.send_header('Content-type', 'application/json')
                self.end_headers()
                self.wfile.write(json.dumps(state).encode())

        server = ThreadingHTTPServer(('127.0.0.1', 0), Command)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        def until(predicate):
            limit = time.monotonic() + 5
            while not predicate() and time.monotonic() < limit:
                app.processEvents()
                time.sleep(.005)
            self.assertTrue(predicate())

        with tempfile.TemporaryDirectory() as temp, patch(
            'observer_assist.hud_manager.PanoramaTelemetryServer', partial(PanoramaTelemetryServer, port=0),
        ), patch.dict(os.environ, {
            'CONSTELLATION_HUD_BRIDGE': f'http://127.0.0.1:{server.server_port}',
            'CONSTELLATION_HUD_TOKEN': 'test-token',
        }):
            settings = QSettings(str(Path(temp)/'test.ini'), QSettings.Format.IniFormat)
            settings.setValue('desktopHudEnabled', True)
            hud_controls.install_class(HudManager)
            manager = HudManager(settings, Path(temp)/'HUDs')
            manager.show()
            controls = manager._constellation_graphics
            try:
                until(lambda: controls.enabled.isChecked())
                self.assertTrue(manager.isVisible())
                self.assertFalse(manager.hud_library.desktop_overlay.isChecked())
                self.assertIsNone(manager._desktop_hud)
                self.assertTrue(server.authorized)
                self.assertEqual(actions[:2], ['ready', 'enable'])
                self.assertIs(manager.hud_library.layout().itemAt(0).widget(), controls)
                self.assertEqual(4, len(controls.slots))
                self.assertIsNotNone(manager._telemetry)
                controls.monitor.setCurrentIndex(1)
                until(lambda: settings.value('constellation/display') == '11')
                for i, button in enumerate(controls.slots, 1):
                    button.click()
                    until(lambda: state['activeSlot'] == i and controls.pending is None)
                controls.refresh.click()
                controls.branding.click()
                until(lambda: controls.refresh_sequence == 1 and 'branding' in actions)

                state['error'] = 'Alt+3 недоступна'
                until(lambda: controls.error_box is not None)
                self.assertEqual(state['error'], controls.error_box.text())
                box_center = controls.error_box.frameGeometry().center()
                self.assertLess((box_center-manager.screen().availableGeometry().center()).manhattanLength(), 8)
                controls.error_box.accept()
                controls.command('status')
                until(lambda: controls.pending is None)
                self.assertIsNone(controls.error_box)
                with patch.object(steam, 'launch_deadlock', side_effect=RuntimeError('Smoke launch failure')):
                    manager.launch_button.click()
                    until(lambda: controls.error_box is not None)
                    self.assertIn('Smoke launch failure', controls.error_box.text())
                    controls.error_box.accept()
                controls.check_native_status()
                self.assertIsNone(controls.error_box)
                manager.hud_library.show_message('Не удалось открыть редактор. Пример ошибки.')
                until(lambda: controls.error_box is not None)
                self.assertEqual(controls.error_box.text(), manager.hud_library.message.text())
                controls.error_box.accept()
                controls.check_native_status()
                self.assertIsNone(controls.error_box)
            finally:
                controls.poll.stop()
                manager.close()
                app.processEvents()


if __name__ == '__main__':
    unittest.main()
