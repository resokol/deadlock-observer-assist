from contextlib import closing
from copy import deepcopy

import pytest

from observer_assist.tournaments import TournamentHistory
from observer_assist.tournament_live_context import build_context
from observer_assist.hud_export import full_export
from stat_manager.history import HistoryStore
from stat_manager.hud_import import apply_hud_import
from test_hud_import import tournament


def frame(identified=True, match_id='456'):
    return {'matchId':match_id,'gameClock':'10:00','teams':[
        {'side':2,'players':[{'name':'Changed nick','heroId':1,'kills':7,
                              **({'_accountId':11} if identified else {})}]},
        {'side':3,'players':[{'name':'Other','heroId':2,'kills':3}]}]}


def context_document():
    data=tournament()
    data['matches']=[]
    doc=full_export(None,tournaments=[data])
    doc['rows'].append(build_context(TournamentHistory(data,'a-id','b-id'),frame(),'456'))
    return doc


@pytest.mark.parametrize('before',[True,False])
def test_authenticated_context_sets_exact_match_pair_and_resolves_verified_account(tmp_path,before):
    with closing(HistoryStore(tmp_path/'history.sqlite')) as store:
        doc=context_document()
        if before:
            store.record_match(frame(False))
        assert apply_hud_import(store,doc,live_context=True)['applied']
        if not before:
            store.record_match(frame(False))
        row,=store.matches(include_incomplete=True)
        assert row['match_id']=='456' and not row['final']
        assert row['tournament']=='Gold Cup' and row['amber_team']=='A' and row['sapphire_team']=='B'
        assert row['players'][0]['account_id']=='11' and row['players'][0]['kills']==7
        assert row['players'][1]['account_id'] is None
        # A different MatchID must not inherit the selected side pair or IDs.
        store.record_match(frame(False,'457'))
        other=next(m for m in store.matches(include_incomplete=True) if m['match_id']=='457')
        assert other['tournament_id'] is None and other['players'][0]['account_id'] is None


def test_manual_file_never_assigns_live_context(tmp_path):
    with closing(HistoryStore(tmp_path/'history.sqlite')) as store:
        store.record_match(frame(False))
        assert apply_hud_import(store,context_document())['applied']
        assert store.matches(include_incomplete=True)[0]['tournament_id'] is None


def test_live_context_reorder_does_not_break_sync_or_merge_wrong_accounts(tmp_path):
    from observer_assist.tournament_live_context import read_context
    with closing(HistoryStore(tmp_path/'history.sqlite')) as store:
        doc=context_document()
        data=doc['tournaments'][0]
        data['teams'][0]['players'].append({'id':'extra','name':'Extra','accountId':'55'})
        source=frame()
        source['teams'][0]['players'].append({'name':'Extra','heroId':9,'_accountId':55,'kills':4})
        row=build_context(TournamentHistory(data,'a-id','b-id'),source,'456')
        doc['rows']=[row]
        assert apply_hud_import(store,doc,live_context=True)['applied']
        unlabelled=deepcopy(source)
        for p in unlabelled['teams'][0]['players']: p.pop('_accountId')
        store.record_match(unlabelled)
        # Reversed spectator roster order, same exact hero and Steam.
        source['teams'][0]['players'].reverse()
        doc['rows']=[build_context(TournamentHistory(data,'a-id','b-id'),source,'456')]
        assert read_context(doc)
        assert apply_hud_import(store,doc,live_context=True)['applied']
        unlabelled=deepcopy(source)
        for p in unlabelled['teams'][0]['players']: p.pop('_accountId')
        store.record_match(unlabelled)
        rows=store.matches(include_incomplete=True)[0]['players']
        assert {p['account_id'] for p in rows if p['side']==2}=={'11','55'}
        assert len(rows)==3


def test_names_update_from_source_and_verified_context_cannot_override_local_correction(tmp_path):
    with closing(HistoryStore(tmp_path/'history.sqlite')) as store:
        doc=context_document()
        assert apply_hud_import(store,doc,live_context=True)['applied']
        store.record_match({**frame(False),'final':True,'winningSide':2})
        store.edit_match('456',duration_seconds=888,confirmed=True)
        original=store.matches()[0]
        data=doc['tournaments'][0]
        data['name']='Renamed Cup'
        data['teams'][0]['name']='Renamed A'
        doc['rows']=[build_context(TournamentHistory(data,'a-id','b-id'),frame(),'456')]
        assert apply_hud_import(store,doc,live_context=True)['applied']
        match=store.matches()[0]
        assert match['tournament']=='Renamed Cup' and match['amber_team']=='Renamed A'
        assert match['duration_seconds']==888
        assert match['amber_team_id']==original['amber_team_id']
        assert store.match_edit_status('456')['editable']
