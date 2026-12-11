from observer_assist.broadcast_directory import BroadcastDirectory
from observer_assist.tournaments import TournamentStore, validate_tournament
import pytest


def test_migration_preserves_existing_registration_ids(tmp_path):
    with TournamentStore(tmp_path/'history.db') as store:
        a=store.create('Cup 1'); b=store.create('Cup 2')
        left=store.add_team(a,'Team A'); other=store.add_team(b,'Team A')
        first=store.add_player(a,left,'Alpha',123)
        store.add_player(b,other,'New Alpha',123)
        directory=BroadcastDirectory(store)
        assert len(directory.teams())==len(directory.players())==1
        profile=directory.players()[0]
        assert profile['accountId']==123
        assert store.get(a)['teams'][0]['players'][0]['id']==first
        directory.assign(a,[directory.teams()[0]['id']])
        assert store.get(a)['teams'][0]['players'][0]['id']==first


def test_catalog_transfer_and_atomic_import(tmp_path):
    with TournamentStore(tmp_path/'history.db') as store:
        directory=BroadcastDirectory(store)
        a=directory.save_team({'name':'A'})
        b=directory.save_team({'name':'B'})
        p=directory.save_player({'nickname':'Alice','accountId':'76561197960265851','teamId':a})
        tid=store.create('Cup')
        local=directory.assign(tid,[a,b])
        original=store.get(tid)['teams'][0]['players'][0]['id']
        directory.save_player({'nickname':'Alice','accountId':123,'teamId':b},p)
        directory.assign(tid,[a,b])
        result=store.get(tid)
        assert result['teams'][1]['players'][0]['id']==original
        assert result['teams'][1]['players'][0]['teamHistory']==[local[a]]
        validate_tournament(result)
        with pytest.raises(ValueError):
            directory.import_rows('teams',[{'name':'C','shortName':'','country':'RU'},{'name':'D','country':'RUS'}])
        assert {t['name'] for t in directory.teams()}=={'A','B'}


def test_transfer_retains_confirmed_match_team_and_player_ids(tmp_path):
    from observer_assist.tournaments import player_team_chain
    with TournamentStore(tmp_path/'history.db') as store:
        directory=BroadcastDirectory(store)
        a,b=[directory.save_team({'name':n}) for n in ('A','B')]
        p=directory.save_player({'nickname':'Alice','accountId':123,'teamId':a})
        directory.save_player({'nickname':'Bob','accountId':456,'teamId':b})
        tid=store.create('Cup')
        local=directory.assign(tid,[a,b])
        store.record(tid,local[a],local[b],2,{'matchId':'123456','gameClock':'20:00','teams':[
            {'side':2,'players':[{'name':'Alice','_accountId':123,'heroId':1,'kills':2}]},
            {'side':3,'players':[{'name':'Bob','_accountId':456,'heroId':2,'kills':1}]}]})
        old=store.get(tid)
        directory.save_player({'nickname':'Alice','accountId':123,'teamId':b},p)
        directory.assign(tid,[a,b])
        new=store.get(tid)
        assert new['matches']==old['matches']
        transferred=next(p for t in new['teams'] for p in t['players'] if p['accountId']==123)
        assert player_team_chain(transferred,local[b])==[local[a],local[b]]
        assert validate_tournament(new)
