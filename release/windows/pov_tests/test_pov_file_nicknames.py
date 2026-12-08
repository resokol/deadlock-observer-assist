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
