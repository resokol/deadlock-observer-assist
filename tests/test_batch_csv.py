import csv
from contextlib import closing
from datetime import datetime, timezone

from stat_manager.batch_csv import export_final_csvs
from stat_manager.history import HistoryStore
from test_alt3_qualification_rates import frame


def test_batch_csv_final_only_dates_scope_and_no_overwrite(tmp_path):
    output = tmp_path / 'csv'
    output.mkdir()
    with closing(HistoryStore(tmp_path/'db', timezone='Europe/Moscow')) as db:
        cup = db.save_tournament('Cup')
        db.save_team(cup, 'A', ['1'])
        db.save_team(cup, 'B', ['2'])
        other = db.save_tournament('Other')
        for mid, tid, stage, hour, final in (
                (10, cup, 'Qualification', 20, True),
                (11, cup, 'Main', 22, True),
                (12, other, 'Qualification', 20, True),
                (13, cup, 'Main', 20, False)):
            row = frame(mid, 1, 2, 600, 6030, 2, 1000)
            row['startedAt'] = datetime(2026, 12, 5, hour, tzinfo=timezone.utc).timestamp()
            row['final'] = row['matchEnded'] = final
            db.record_match(row, tournament_id=tid, season=stage)
        assert export_final_csvs(db, output, tournament_id=cup).saved == 2
        assert sorted(p.name for p in output.iterdir()) == ['10_05.12.26.csv', '11_06.12.26.csv']
        target = output / '10_05.12.26.csv'
        with target.open(encoding='utf-8-sig', newline='') as source:
            rows = list(csv.DictReader(source))
        assert len(rows) == 2
        assert {r['match_id'] for r in rows} == {'10'}
        assert {r['team_name'] for r in rows} == {'A', 'B'}
        assert {r['hero_damage'] for r in rows} == {'6030'}
        assert {r['side'] for r in rows} == {'1', '2'}
        assert {r['winning_side'] for r in rows} == {'1'}
        target.write_text('operator edit', encoding='utf-8')
        second = export_final_csvs(db, output, tournament_id=cup)
        assert (second.saved, second.skipped, second.errors) == (0, 2, ())
        assert target.read_text(encoding='utf-8') == 'operator edit'
        everything = export_final_csvs(db, output)
        assert (everything.saved, everything.skipped, everything.errors) == (1, 2, ())
        assert (output/'12_05.12.26.csv').exists()
