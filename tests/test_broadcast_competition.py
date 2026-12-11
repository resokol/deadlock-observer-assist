from observer_assist.broadcast_competition import elimination_bracket,resolve_series,CompetitionCalendar,standings
from observer_assist.tournaments import TournamentStore
import pytest


@pytest.mark.parametrize('count',[2,3,4,5,8,11,16])
@pytest.mark.parametrize('double',[False,True])
def test_bracket_progression_and_byes(count,double):
    teams=[str(i) for i in range(count)]
    tournament={'competition':{'series':elimination_bracket(teams,1,double)},'matches':[]}
    for _ in range(4*count):
        rows=resolve_series(tournament)
        playable=next((r for r in rows if r['ready'] and not r['done']),None)
        if not playable:break
        match=next(r for r in tournament['competition']['series'] if r['id']==playable['id'])
        match['score']=[1,0]
    assert all(r['done'] for r in resolve_series(tournament))
    finished=resolve_series(tournament)
    if double:
        assert finished[-1]['status']=='cancelled'
        assert len([s for s in finished if s['status']=='finished'])==2*count-2
    else:
        assert len([s for s in finished if s['status']=='finished'])==count-1


def test_grand_final_reset():
    tournament={'competition':{'series':elimination_bracket(['A','B'],1,True)},'matches':[]}
    matches=tournament['competition']['series']
    matches[0]['score']=[1,0]
    matches[1]['score']=[0,1]
    rows=resolve_series(tournament)
    assert rows[-1]['ready'] and not rows[-1]['done']
    matches[-1]['score']=[1,0]
    assert resolve_series(tournament)[-1]['winner']=='A'


def test_groups_draw_points_and_qualification(tmp_path):
    with TournamentStore(tmp_path/'cup.db') as store:
        cup=store.create('Cup')
        a,b,c,d=[store.add_team(cup,t) for t in ('A','B','C','D')]
        calendar=CompetitionCalendar(store)
        calendar.configure(cup,[('A',[a,b]),('B',[c,d])],group_best_of=2,advancing=1,playoff_format='single',playoff_best_of=3,draw_points=1)
        data=store.get(cup); series=data['competition']['series']
        calendar.edit_series(cup,series[0]['id'],best_of=2,date='',score=[1,1],label='A')
        calendar.edit_series(cup,series[1]['id'],best_of=2,date='',score=[2,0],label='B')
        updated=store.get(cup)
        assert [r['points'] for r in standings(updated,updated['competition']['groups'][0])]==[1,1]
        calendar.start_playoff(cup)
        assert resolve_series(store.get(cup))[-1]['ready']


def test_swiss_16_teams_3_wins_3_losses_exact_33_series(tmp_path):
    from collections import defaultdict
    from observer_assist.broadcast_competition import configure_swiss,swiss_candidates,swiss_standings
    with TournamentStore(tmp_path/'swiss.db') as store:
        tid=store.create('EMD.ONE CUP')
        for i in range(16):store.add_team(tid,f'Team {i+1}')
        with store._db:
            data=store.get(tid)
            configure_swiss(data,best_of=1,qualify=3,eliminate=3,playoff_format='double',playoff_best_of=3)
            store._write(data)
        calendar=CompetitionCalendar(store)
        for number,expected in enumerate([8,8,8,6,3],1):
            n,rows=swiss_candidates(store.get(tid))
            assert n==number
            by_score=defaultdict(list)
            for r in rows:by_score[r['wins'],r['losses']].append(r['teamId'])
            pairs=[(members[i],members[i+1]) for members in by_score.values() for i in range(0,len(members),2)]
            assert len(pairs)==expected
            calendar.add_swiss_round(tid,pairs)
            matches=[m for m in resolve_series(store.get(tid)) if m.get('swissRound')==number]
            with pytest.raises(ValueError,match='завершите'):calendar.add_swiss_round(tid,pairs)
            for m in matches:calendar.edit_series(tid,m['id'],best_of=1,date='',score=[1,0],label=m['label'])
        final=store.get(tid)
        assert len([s for s in resolve_series(final) if s.get('swissRound')])==33
        assert len([r for r in swiss_standings(final) if r['status']=='qualified'])==8
        assert len([r for r in swiss_standings(final) if r['status']=='eliminated'])==8
        calendar.start_playoff(tid)
        assert len([r for r in resolve_series(store.get(tid)) if r['bracket']=='upper'])==7
