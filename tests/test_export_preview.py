from contextlib import closing
from stat_manager.export_preview import build_export_preview
from stat_manager.history import HistoryStore
from stat_manager.report_exports import report_id,report_table
from observer_assist.dsm_overlay_history import lan_history_id
from test_alt3_qualification_rates import frame


def test_preview_uses_exact_report_rows_and_header_count(tmp_path):
    with closing(HistoryStore(tmp_path/'db')) as db:
        cup=db.save_tournament('Cup')
        db.save_team(cup,'A',['1'])
        db.save_team(cup,'B',['2'])
        for mid in range(10,17):
            db.record_match(frame(mid,1,2,600,1000*mid,2,1000),tournament_id=cup,season='Qualification')
        key=report_id(cup,'matches',season='Qualification')
        preview=build_export_preview(db,key)
        headers,rows=report_table(db,key)
        assert preview.headers==tuple(headers) and preview.rows==tuple(map(tuple,rows[:5]))
        assert preview.total==7
        hist=build_export_preview(db,lan_history_id(cup,season='Qualification'))
        assert hist.history and hist.total==7 and len(hist.rows)==5
        assert hist.rows[0][3]=='A'
        live=build_export_preview(db,'live-current',(('name','kills'),(('Player',3),)))
        assert live.rows==(('Player',3),) and live.total==1


def test_live_preview_includes_both_complete_teams_in_export_order():
    rows = tuple((side, f'Player {slot}') for side in ('Amber', 'Sapphire') for slot in range(6))
    for dataset in ('live-current', 'hud-2-live-players'):
        preview = build_export_preview(None, dataset, (('Team', 'Name'), rows))
        assert preview.rows == rows
        assert preview.total == 12
