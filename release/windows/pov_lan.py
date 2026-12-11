"""Accept the HUD's read-only local URLs while retaining older signed URLs."""

def patch_pov_lan(package, replace_once):
    remote = package / 'pov_remote.py'
    replace_once(remote, 'import json\n', 'import json\nfrom ipaddress import IPv4Address\n')
    replace_once(remote, 'from .match_stats import STATS_ROUTE\n',
                 'from .match_stats import STATS_ROUTE, is_lan_address\n')
    replace_once(remote, '«Копировать URL для Pop Manager»', '«Копировать URL для POV Manager»')
    replace_once(remote, """        if not tokens or not tokens[0]:
            self.status.emit(f'В ссылке нет ключа доступа. {HUD_LINK_HINT}')
            return False
        if len(tokens) != 1:
            self.status.emit(f'В ссылке несколько ключей доступа. {HUD_LINK_HINT}')
            return False
""", """        # Signed URLs from older HUD versions remain supported. Bare
        # addresses are accepted only for the same private IPv4 LAN scope
        # used by the HUD's read-only server, or local loopback.
        if len(tokens) > 1:
            self.status.emit(f'В ссылке несколько ключей доступа. {HUD_LINK_HINT}')
            return False
        if tokens and not tokens[0]:
            self.status.emit(f'В ссылке пустой ключ доступа. {HUD_LINK_HINT}')
            return False
        if not tokens:
            try:
                host = IPv4Address(url.host())
            except ValueError:
                host = None
            if host is None or not (host.is_loopback or is_lan_address(host)):
                self.status.emit(f'URL без ключа доступен только для локального IPv4. {HUD_LINK_HINT}')
                return False
""")
    desk = package / 'pop_roster_desk.py'
    replace_once(desk,
        'self.address.setEchoMode(QLineEdit.EchoMode.PasswordEchoOnEdit if remote else QLineEdit.EchoMode.Normal)',
        'self.address.setEchoMode(QLineEdit.EchoMode.Normal)')


def adapt_pov_lan_tests(tests, replace_once):
    path = tests / 'test_pov_remote.py'
    replace_once(path, "assert 'Копировать URL для Pop Manager' in messages[-1]",
                 "assert 'Копировать URL для POV Manager' in messages[-1]")
    replace_once(path, """        assert not remote.set_url(origin + '/api/v1/stats')
        assert 'ключа доступа' in messages[-1]
""", """        assert not remote.set_url('https://example.com/api/v1/stats')
        assert 'локального IPv4' in messages[-1]
        assert not remote.set_url(origin + '/api/v1/stats?token=')
        assert 'пустой ключ доступа' in messages[-1]
        assert not remote.set_url(origin + '/api/v1/stats?token=a&token=b')
        assert 'несколько ключей доступа' in messages[-1]
""")
