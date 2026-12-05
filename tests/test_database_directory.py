from contextlib import closing
import sqlite3

import pytest

from observer_assist.database_directory import ACTIVE,PENDING,DatabaseDirectory
from stat_manager.qt_settings import JsonSettings


def db(path, value):
    path.parent.mkdir(parents=True,exist_ok=True)
    conn=sqlite3.connect(path)
    conn.execute('PRAGMA journal_mode=WAL')
    conn.execute('CREATE TABLE data(value TEXT)')
    conn.execute('INSERT INTO data VALUES(?)',(value,))
    conn.commit()
    return conn


def read(path):
    with closing(sqlite3.connect(path)) as conn:
        return conn.execute('SELECT value FROM data').fetchall()


def test_database_move_preserves_wal_and_originals(tmp_path):
    old=tmp_path/'old'
    settings=JsonSettings(tmp_path/'settings.json')
    target=tmp_path/'New DB'
    target.mkdir()
    with closing(db(old/'tournaments.sqlite3','tournament')) as t, closing(db(old/'history.sqlite3','match')) as h:
        (old/'tournaments.recovery').mkdir()
        (old/'tournaments.recovery'/'receipt.json').write_text('receipt')
        (old/'history-backups').mkdir()
        (old/'history-backups'/'backup.sqlite3').write_bytes(b'backup')
        storage=DatabaseDirectory(settings,old,databases=('tournaments.sqlite3','history.sqlite3'),
            folders=('tournaments.recovery','history-backups'))
        storage.request(target)
        assert not list(target.iterdir()) and storage.current==old.resolve()
        restored=DatabaseDirectory(JsonSettings(settings.path),old,databases=storage.databases,folders=storage.folders)
        assert restored.prepare()==target.resolve()
        assert read(target/'tournaments.sqlite3')==[('tournament',)]
        assert read(target/'history.sqlite3')==[('match',)]
        assert (target/'tournaments.recovery'/'receipt.json').read_text()=='receipt'
        assert (target/'history-backups'/'backup.sqlite3').read_bytes()==b'backup'
        assert read(old/'history.sqlite3')==[('match',)]
        assert JsonSettings(settings.path).value(ACTIVE)==str(target.resolve())
        assert JsonSettings(settings.path).value(PENDING) is None


def test_nonempty_target_never_overwrites_and_pending_retries(tmp_path):
    old=tmp_path/'old';target=tmp_path/'target'
    with closing(db(old/'history.sqlite3','old')):pass
    settings=JsonSettings(tmp_path/'settings.json')
    storage=DatabaseDirectory(settings,old,databases=('history.sqlite3',))
    storage.request(target)
    with closing(db(target/'history.sqlite3','unrelated')):pass
    storage=DatabaseDirectory(JsonSettings(settings.path),old,databases=('history.sqlite3',))
    assert storage.prepare()==old.resolve() and storage.error
    assert read(target/'history.sqlite3')==[('unrelated',)]
    assert read(old/'history.sqlite3')==[('old',)]
    with pytest.raises(ValueError):
        storage.request(target)


def test_dsm_archives_and_missing_selected_drive(tmp_path):
    old=tmp_path/'old'
    with closing(db(old/'history.sqlite3','match')):pass
    for name in ('snapshots.jsonl','snapshots-2026.jsonl.gz'):
        (old/name).write_bytes(b'raw')
    settings=JsonSettings(tmp_path/'settings.json')
    storage=DatabaseDirectory(settings,old,databases=('history.sqlite3',),archives=True)
    target=tmp_path/'new'
    storage.request(target)
    assert storage.prepare()==target.resolve()
    assert (target/'snapshots.jsonl').read_bytes()==b'raw'
    assert (target/'snapshots-2026.jsonl.gz').read_bytes()==b'raw'
    target.rename(tmp_path/'disconnected')
    with pytest.raises(OSError,match='unavailable'):
        DatabaseDirectory(JsonSettings(settings.path),old,databases=('history.sqlite3',)).prepare()


def test_failed_sqlite_integrity_never_switches(tmp_path):
    old=tmp_path/'old';old.mkdir()
    (old/'history.sqlite3').write_bytes(b'corrupt data')
    settings=JsonSettings(tmp_path/'settings.json')
    storage=DatabaseDirectory(settings,old,databases=('history.sqlite3',))
    target=tmp_path/'target'
    storage.request(target)
    assert storage.prepare()==old.resolve() and storage.error
    assert not target.exists()
    assert JsonSettings(settings.path).value(ACTIVE) is None


def test_fresh_install_and_cancel(tmp_path):
    settings=JsonSettings(tmp_path/'settings.json')
    old=tmp_path/'default'
    storage=DatabaseDirectory(settings,old,databases=('history.sqlite3',))
    target=tmp_path/'new'
    storage.request(target)
    assert storage.prepare()==target.resolve()
    assert target.is_dir()
    storage.request(tmp_path/'other')
    storage.request(target)
    assert not storage.pending
