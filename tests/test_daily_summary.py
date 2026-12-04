from datetime import datetime, timezone
from contextlib import closing
import json

from observer_assist.dsm_overlay_history import decode_history
from stat_manager.daily_summary import encode_daily_summary
from stat_manager.history import HistoryStore
from test_alt3_qualification_rates import frame


def test_day_summary_uses_local_match_start_filters_finals_and_is_importable(tmp_path):
    with closing(HistoryStore(tmp_path/'db',timezone='Europe/Moscow')) as db:
        event=db.save_tournament('Cup')
        db.save_team(event,'A',['1']);db.save_team(event,'B',['2'])
        def played(mid,day,hour,final=True):
            row=frame(mid,1,2,600,6000,2,1000)
            row.update(startedAt=int(datetime(2026,12,day,hour,tzinfo=timezone.utc).timestamp()),
                       final=final,matchEnded=final)
            return row
        db.record_match(played(100,4,22),tournament_id=event,season='Qualification')
        db.record_match(played(101,5,20),tournament_id=event,season='Qualification')
        db.record_match(played(102,5,22),tournament_id=event,season='Main')
        db.record_match(played(103,5,8,False),tournament_id=event,season='Qualification')
        raw=encode_daily_summary(db,event,'2026-12-05')
        report=json.loads(raw)
        assert report['receivedMatchCount']==report['includedMatchCount']==2
        assert report['summary']['matches']==2
        assert {m['id'] for m in decode_history(raw)['matches']}=={'100','101'}
