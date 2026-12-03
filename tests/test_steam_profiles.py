import json

from observer_assist import steam_profiles


def test_current_steam_display_name_uses_exact_steam_id(monkeypatch):
    calls = []
    def read(url, accept):
        calls.append((url, accept))
        return b'<profile><steamID64>76561197960265829</steamID64><steamID><![CDATA[Name & Nick]]></steamID></profile>'
    monkeypatch.setattr(steam_profiles, '_read', read)
    assert steam_profiles.lookup_steam_nickname('101') == 'Name & Nick'
    assert calls == [('https://steamcommunity.com/profiles/76561197960265829/?xml=1', 'application/xml')]


def test_lookup_falls_back_to_public_api_and_never_accepts_wrong_account(monkeypatch):
    calls = []
    def read(url, accept):
        calls.append(url)
        if 'steamcommunity' in url:
            return b'<profile><steamID64>76561197960265830</steamID64><steamID>Wrong</steamID></profile>'
        return json.dumps([{'account_id': 102, 'personaname': 'Wrong'},
                           {'account_id': 101, 'personaname': 'Correct', 'realname': 'Ignored'}]).encode()
    monkeypatch.setattr(steam_profiles, '_read', read)
    assert steam_profiles.lookup_steam_nickname('76561197960265829') == 'Correct'
    assert calls[-1].endswith('/v1/players/steam?account_ids=101')


def test_lookup_unavailable_keeps_registration_id(monkeypatch):
    def fail(*_):
        raise OSError('offline')
    monkeypatch.setattr(steam_profiles, '_read', fail)
    assert steam_profiles.lookup_steam_nickname(101) is None
