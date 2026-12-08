from PySide6.QtWidgets import QDialog, QComboBox

from observer_assist.pop_tournament import TournamentPlayer, parse_roster
from test_camera_vdo_publish import guid
from test_camera_workflow import snapshot
from test_pop_roster_desk import TournamentPreset, desk, set_tournament_file
from test_vmix_control import app, fake_api, wait_for


def test_csv_can_load_rosters_beyond_eight_teams():
    headers=[f'Team {i}' for i in range(200)]
    text=','.join(headers)+'\n'+ '\n'.join(','.join(f'Player {i}-{slot}' for i in range(200)) for slot in range(6))
    players=parse_roster(text.encode())
    assert len(players)==1200
    assert TournamentPlayer('Team 199','Player 199-5') in players


def test_apply_prompts_missing_game_alias_and_uses_tournament_title(desk, fake_api, tmp_path, monkeypatch):
    preset=TournamentPreset()
    fake_api.answer=preset.answer
    names=['Different Steam nickname', *(f'Player{i}' for i in range(2,13))]
    snapshot(desk,names)
    path=tmp_path/'nicks.txt'
    path.write_text('\n'.join(['Tournament Star', *names[1:]]),encoding='utf8')
    set_tournament_file(desk,path)
    calls=[]
    def select(dialog):
        assert not preset.writes
        choices=dialog.findChildren(QComboBox)
        assert len(choices)==1
        choices[0].setCurrentText('Tournament Star')
        calls.append(True)
        return QDialog.DialogCode.Accepted
    monkeypatch.setattr(QDialog,'exec',select)
    desk.apply.click()
    wait_for(lambda:desk.job is None)
    assert calls==[True]
    assert preset.inputs[guid(1)]['title']==preset.text[guid(27)]=='Tournament Star'
    assert desk.payload['hud_slots']['1']==names[0]
    assert desk.tournament.aliases(str(path))['different steam nickname']==TournamentPlayer('','Tournament Star').key
    desk.apply.click()
    wait_for(lambda:desk.job is None)
    assert calls==[True]  # saved aliases do not prompt again


def test_cancelled_mapping_never_writes_to_vmix(desk,fake_api,tmp_path,monkeypatch):
    preset=TournamentPreset()
    fake_api.answer=preset.answer
    names=[f'Game{i}' for i in range(12)]
    snapshot(desk,names)
    path=tmp_path/'nicks.txt'
    path.write_text('\n'.join(f'Tournament{i}' for i in range(12)),encoding='utf8')
    set_tournament_file(desk,path)
    monkeypatch.setattr(QDialog,'exec',lambda dialog:QDialog.DialogCode.Rejected)
    desk.apply.click()
    wait_for(lambda:desk.job is None)
    assert not preset.writes
    assert not desk.tournament.aliases(str(path))


def test_file_mode_waits_for_hud_positions_then_applies_tournament_aliases(desk,fake_api,tmp_path,monkeypatch):
    import json
    from urllib.parse import urlsplit

    preset=TournamentPreset()
    names=['Live Steam nick', *(f'Player{i}' for i in range(2,13))]
    packet={'version':1,'status':'waiting','panorama_match_id':'150779937','reason':'no_recent_sample'}
    def answer(path):
        if urlsplit(path).path=='/api/v1/pov/match':
            return 200,{},json.dumps(packet).encode()
        return preset.answer(path)
    fake_api.answer=answer
    desk.source.setCurrentIndex(desk.source.findData('remote'))
    desk.address.setText(f'http://127.0.0.1:{fake_api.server_port}/api/v1/pov/match?token=test')
    desk.connect_button.click()
    wait_for(lambda:desk.match_id=='150779937')
    path=tmp_path/'tournament.txt'
    path.write_text('\n'.join(['Tournament Star', *names[1:]]),encoding='utf8')
    set_tournament_file(desk,path)
    assert not desk.names and not desk.apply.isEnabled()
    packet.update(status='live',panorama_slots=dict(zip(map(str,range(1,13)),names)),
                  panorama_observed_slot=1)
    packet.pop('reason')
    wait_for(lambda:desk.names==tuple(names) and desk.apply.isEnabled())
    def select(dialog):
        dialog.findChildren(QComboBox)[0].setCurrentText('Tournament Star')
        return QDialog.DialogCode.Accepted
    monkeypatch.setattr(QDialog,'exec',select)
    desk.apply.click()
    wait_for(lambda:desk.job is None)
    assert preset.text[guid(27)]=='Tournament Star'
    assert desk.names==tuple(names)
    assert desk.payload['hud_slots']['1']==names[0]


def test_switching_nickname_source_preserves_identical_live_hud_connection(desk,fake_api,tmp_path):
    import json
    from urllib.parse import urlsplit
    from PySide6.QtTest import QTest

    preset=TournamentPreset()
    names=tuple(f'Game nickname {i}' for i in range(1,13))
    packet={'version':1,'status':'live','panorama_match_id':'150779937',
            'panorama_slots':dict(zip(map(str,range(1,13)),names)),
            'panorama_observed_slot':7}
    observed=[]
    def answer(path):
        if urlsplit(path).path=='/api/v1/pov/match':
            observed.append(path)
            return 200,{},json.dumps(packet).encode()
        return preset.answer(path)
    fake_api.answer=answer
    desk.tournament.mode.setCurrentIndex(desk.tournament.mode.findData('match'))
    desk.source.setCurrentIndex(desk.source.findData('remote'))
    desk.address.setText(f'http://127.0.0.1:{fake_api.server_port}/api/v1/pov/match?token=test')
    desk.connect_button.click()
    wait_for(lambda:desk.names==names and desk.apply.isEnabled())
    baseline=desk.connected_to
    path=tmp_path/'different-nicknames.txt'
    path.write_text('\n'.join(f'Tournament nickname {i}' for i in range(1,13)),encoding='utf8')
    for mode in ('file','match','file'):
        desk.tournament.source.setText(str(path))
        desk.tournament.mode.setCurrentIndex(desk.tournament.mode.findData(mode))
        count=len(observed)
        wait_for(lambda:len(observed)>count)
        QTest.qWait(100)
        assert desk.connected_to==baseline
        assert desk.match_id=='150779937'
        assert desk.names==names and desk.apply.isEnabled()
        assert not preset.writes
