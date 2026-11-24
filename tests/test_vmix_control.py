import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Event, Thread
from time import monotonic, sleep
from urllib.parse import parse_qs, urlsplit

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtWidgets import QApplication

from observer_assist import vmix_control


TARGET = '961935d1-a250-4a9b-8397-cb3be7c25499'
SOURCE_A = 'f2f903de-22e8-4af2-a795-d48c8dd48244'
INPUTS = f'''<vmix><inputs>
<input key="{TARGET}" number="12" title="Deadlock POV" />
<input key="{SOURCE_A}" number="8" title="POV A &amp; B" />
<input key="92394160-0c38-4c63-9829-4c0c62a4fed5" number="3" title="POV B" />
<input key="6315fd7f-ab86-496b-b8ff-9d66bfc18484" number="5" title="POV C" />
</inputs><active>1</active><preview>2</preview></vmix>'''.encode()


@pytest.fixture
def fake_api():
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.server.requests.append(self.path)
            status, headers, body = self.server.answer(self.path)
            self.send_response(status)
            for key, value in headers.items():
                self.send_header(key, value)
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Connection', 'close')
            self.end_headers()
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass

        def log_message(self, *args):
            pass

    with ThreadingHTTPServer(('127.0.0.1', 0), Handler) as server:
        server.requests = []
        server.answer = default_answer
        thread = Thread(target=server.serve_forever, kwargs={'poll_interval': 0.02}, daemon=True)
        thread.start()
        try:
            yield server
        finally:
            server.shutdown()
            thread.join()


@pytest.fixture(scope='session')
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def control(app):
    controller = vmix_control.VmixPovControl()
    yield controller
    controller.close()
    controller.deleteLater()
    app.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def default_answer(path):
    return 200, {}, INPUTS if path == '/api/' else b''


def wait_for(check):
    for _ in range(200):
        if check():
            return
        process_events(10)
    assert check()


def process_events(milliseconds):
    until = monotonic() + milliseconds / 1000
    while monotonic() < until:
        QCoreApplication.processEvents()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        sleep(0.002)


def commands(paths):
    values = [parse_qs(urlsplit(path).query) for path in paths if urlsplit(path).query]
    assert all(query.get('Function') == ['SetLayer'] for query in values)
    return [(query['Input'][0], query['Value'][0]) for query in values]


@pytest.mark.parametrize(('target', 'source'), [('Deadlock POV', SOURCE_A.upper()),
                                               (TARGET, 'POV A & B'), ('12', '8')])
def test_only_switches_the_dedicated_composite_and_deduplicates_names(control, fake_api, target, source):
    control.configure('127.0.0.1', fake_api.server_port, target, 2, {'  Élise  Storm ': source}, True)
    control.observe('E\u0301LISE storm')
    wait_for(lambda: len(fake_api.requests) == 2)
    assert fake_api.requests[0] == '/api/'
    assert '%2C' in fake_api.requests[1]
    assert commands(fake_api.requests) == [(TARGET, '2,8')]
    control.observe(' élise  storm ')
    process_events(60)
    assert len(fake_api.requests) == 2


@pytest.mark.parametrize('blocked_request', ['/api/', '1%2C8'])
def test_latest_pov_wins_while_previous_request_is_in_flight(control, fake_api, blocked_request):
    release = Event()
    requests_before_switch = 1 if blocked_request == '/api/' else 2

    def answer(path):
        if (len(fake_api.requests) == requests_before_switch and blocked_request in path):
            release.wait(2)
        return default_answer(path)

    fake_api.answer = answer
    control.configure('127.0.0.1', fake_api.server_port, TARGET, 1,
                      {'A': '8', 'B': '3', 'C': '5'}, True)
    control.observe('A')
    try:
        wait_for(lambda: len(fake_api.requests) == requests_before_switch)
        control.observe('B')
        control.observe('C')
        process_events(60)
        assert len(fake_api.requests) == requests_before_switch
    finally:
        release.set()
    wait_for(lambda: len(fake_api.requests) == requests_before_switch + 2)
    expected = [(TARGET, '1,8')] if requests_before_switch == 2 else []
    assert commands(fake_api.requests) == expected + [(TARGET, '1,5')]


def test_reconfigure_discards_stale_lookup_and_reconciles_the_current_player(control, fake_api):
    release = Event()

    def answer(path):
        if path == '/api/' and len(fake_api.requests) == 1:
            release.wait(2)
        return default_answer(path)

    fake_api.answer = answer
    control.configure('127.0.0.1', fake_api.server_port, TARGET, 1, {'A': '8'}, True)
    control.observe('A')
    try:
        wait_for(lambda: len(fake_api.requests) == 1)
        control.configure('127.0.0.1', fake_api.server_port, TARGET, 4, {'A': '3'}, True)
        wait_for(lambda: len(fake_api.requests) == 3)
    finally:
        release.set()
    process_events(50)
    assert commands(fake_api.requests) == [(TARGET, '4,3')]


def test_disabling_cancels_pending_lookup_and_reenabling_uses_latest_player(control, fake_api):
    release = Event()

    def answer(path):
        if path == '/api/' and len(fake_api.requests) == 1:
            release.wait(2)
        return default_answer(path)

    fake_api.answer = answer
    config = ('127.0.0.1', fake_api.server_port, TARGET, 1, {'A': '8', 'B': '3'})
    control.configure(*config, True)
    control.observe('A')
    try:
        wait_for(lambda: len(fake_api.requests) == 1)
        control.configure(*config, False)
        control.observe('B')
    finally:
        release.set()
    process_events(60)
    assert fake_api.requests == ['/api/']
    control.configure(*config, True)
    wait_for(lambda: len(fake_api.requests) == 3)
    assert commands(fake_api.requests) == [(TARGET, '1,3')]


def test_retries_at_most_once_and_only_until_the_selected_player_changes(control, fake_api, monkeypatch):
    monkeypatch.setattr(vmix_control, 'RETRY_DELAY_MS', 25)
    fake_api.answer = lambda path: (500, {}, b'') if '1%2C8' in path else default_answer(path)
    control.configure('127.0.0.1', fake_api.server_port, TARGET, 1, {'A': '8', 'B': '3'}, True)
    control.observe('A')
    wait_for(lambda: len(fake_api.requests) == 4)
    control.observe(' a ')
    process_events(100)
    assert commands(fake_api.requests) == [(TARGET, '1,8'), (TARGET, '1,8')]
    control.observe('B')
    wait_for(lambda: len(fake_api.requests) == 6)
    assert commands(fake_api.requests)[-1] == (TARGET, '1,3')


def test_replacement_selection_cancels_delayed_retry(control, fake_api, monkeypatch):
    monkeypatch.setattr(vmix_control, 'RETRY_DELAY_MS', 800)
    fake_api.answer = lambda path: (500, {}, b'') if '1%2C8' in path else default_answer(path)
    messages = []
    control.status.connect(messages.append)
    control.configure('127.0.0.1', fake_api.server_port, TARGET, 1, {'A': '8', 'B': '3'}, True)
    control.observe('A')
    wait_for(lambda: any('500' in message for message in messages))
    control.observe('B')
    wait_for(lambda: len(fake_api.requests) == 4)
    process_events(850)
    assert commands(fake_api.requests) == [(TARGET, '1,8'), (TARGET, '1,3')]


def test_timeout_does_not_block_latest_selection(control, fake_api, monkeypatch):
    monkeypatch.setattr(vmix_control, 'REQUEST_TIMEOUT_MS', 100)
    release = Event()

    def answer(path):
        if path == '/api/' and len(fake_api.requests) == 1:
            release.wait(2)
        return default_answer(path)

    fake_api.answer = answer
    control.configure('127.0.0.1', fake_api.server_port, TARGET, 1, {'A': '8', 'B': '3'}, True)
    control.observe('A')
    try:
        wait_for(lambda: len(fake_api.requests) == 1)
        control.observe('B')
        wait_for(lambda: len(fake_api.requests) == 3)
    finally:
        release.set()
    assert commands(fake_api.requests) == [(TARGET, '1,3')]


def test_never_follows_redirects(control, fake_api):
    fake_api.answer = lambda path: (302, {'Location': '/other'}, b'')
    messages = []
    control.status.connect(messages.append)
    control.configure('127.0.0.1', fake_api.server_port, TARGET, 1, {'A': '8'}, True)
    control.observe('A')
    wait_for(lambda: any('302' in message for message in messages))
    process_events(60)
    assert fake_api.requests == ['/api/']


@pytest.mark.parametrize('source', ['not a real input', TARGET, 'POV A & B'])
def test_rejects_missing_self_referencing_and_ambiguous_inputs(control, fake_api, source):
    duplicated = INPUTS.replace(b'title="POV B"', b'title="POV A &amp; B"')
    fake_api.answer = lambda path: (200, {}, duplicated)
    messages = []
    control.status.connect(messages.append)
    control.configure('127.0.0.1', fake_api.server_port, TARGET, 1, {'A': source}, True)
    control.observe('A')
    wait_for(lambda: len(fake_api.requests) == 1 and len(messages) >= 2)
    process_events(60)
    assert fake_api.requests == ['/api/']


def test_manual_switch_with_closed_game_and_failed_match_lookup(app, fake_api, tmp_path):
    from PySide6.QtCore import QSettings
    from observer_assist.hud_pov import VmixPovPanel
    from observer_assist.source_tv_panel import SourceTvPanel

    settings = QSettings(str(tmp_path / 'manager.ini'), QSettings.Format.IniFormat)
    panel = VmixPovPanel(settings)
    source = SourceTvPanel()
    source.roster_changed.connect(panel.set_source_tv_roster)
    try:
        panel.enabled.setChecked(True)
        panel.mode.setCurrentIndex(panel.mode.findData(True))
        panel.address.setText('127.0.0.1')
        panel.port.setValue(fake_api.server_port)
        panel.target.setText(TARGET)
        panel._add_row('Saved player', '8')
        panel._apply(save=True)
        source.consume({'type': 'snapshot', 'players': [{'name': 'Match player'}]})
        panel.fill_roster.click()
        row = panel.mapping.rowCount() - 1
        assert panel.mapping.item(row, 0).text() == 'Match player'
        panel.mapping.item(row, 1).setText('3')
        panel._apply(save=True)
        source.consume({'type': 'error', 'message': 'HTTP 400'})
        assert not panel.fill_roster.isEnabled()
        assert fake_api.requests == []
        for player, count in [('Saved player', 1), ('Match player', 2)]:
            panel.manual_player.setCurrentText(player)
            panel.take.click()
            panel.observe(None)
            panel.observe({'selected': {'player': 'Another player'}})
            wait_for(lambda: len(commands(fake_api.requests)) == count)
        assert commands(fake_api.requests) == [(TARGET, '1,8'), (TARGET, '1,3')]
    finally:
        panel.control.close()
        panel.close()
        source.close()
