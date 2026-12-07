from pathlib import Path
from zipfile import ZipFile
import pytest

from observer_assist.database_directory import DatabaseDirectory
from stat_manager.history import HistoryStore
from stat_manager.qt_settings import JsonSettings
from stat_manager.portable_backup import create_backup, restore_backup, schedule_restore, apply_restore
from test_parallel_stat_manager import frame


def test_portable_database_with_live_wal_and_pending_queue(tmp_path):
    old=tmp_path/'old'
    store=HistoryStore(old/'history.sqlite3')
    tournament=store.save_tournament('Cup A')
    store.register_match_intake(['11','12'],tournament,'Qualification')
    store.record_match(frame(11,30,1000,True))
    archive=tmp_path/'backup.zip'
    create_backup(store.path,archive,['11','12'])
    with ZipFile(archive) as z:
        assert set(z.namelist())=={'history.sqlite3','manifest.json'}
    target=restore_backup(archive,tmp_path/'restored')
    settings=JsonSettings(tmp_path/'settings.json')
    settings.setValue('cloud_bindings',[{'credentials':'secret.json'}])
    settings.setValue('source','secret-url')
    settings.setValue('hud_source_contexts',{'id':[tournament,'Old']})
    settings.setValue('final_match_ids','99')
    schedule_restore(settings,target)
    settings=JsonSettings(settings.path)
    storage=DatabaseDirectory(settings,old,databases=('history.sqlite3',))
    apply_restore(settings,storage)
    assert storage.prepare()==target
    assert settings.value('final_match_ids')=='11\n12'
    assert settings.value('cloud_bindings')==[]
    assert settings.value('hud_source_contexts')=={}
    assert settings.value('source')=='secret-url'
    restored=HistoryStore(target/'history.sqlite3')
    assert restored.capture_context('11',(0,''))==(tournament,'Qualification')
    assert restored.match_intake_contexts(['12'])=={'12':(tournament,'Qualification')}
    restored.record_match(frame(12,80,2000,True))
    assert restored.capture_context('12',(0,''))==(tournament,'Qualification')
    assert len(store.matches(include_incomplete=True))==1
    restored.close()
    store.close()


def test_invalid_archive_and_existing_folder_never_replace_data(tmp_path):
    store=HistoryStore(tmp_path/'old'/'history.sqlite3')
    archive=tmp_path/'backup.zip'
    create_backup(store.path,archive,[])
    target=tmp_path/'other'
    target.mkdir()
    sentinel=target/'important.txt'
    sentinel.write_text('keep')
    with pytest.raises(ValueError):
        restore_backup(archive,target)
    assert sentinel.read_text()=='keep'
    with ZipFile(archive) as z:
        manifest=z.read('manifest.json')
    bad=tmp_path/'bad.zip'
    with ZipFile(bad,'w') as z:
        z.writestr('manifest.json',manifest)
        z.writestr('history.sqlite3',b'invalid')
    with pytest.raises(ValueError):
        restore_backup(bad,tmp_path/'bad')
    assert not (tmp_path/'bad').exists()
    store.close()


def test_removed_archived_id_not_restored_to_queue(tmp_path):
    store=HistoryStore(tmp_path/'old'/'history.sqlite3')
    store.register_match_intake(['11','12'],0,'')
    store.record_match(frame(12))
    store.reconcile_match_intake(['11'])
    archive=tmp_path/'backup.zip'
    create_backup(store.path,archive,['11'])
    with ZipFile(archive) as z:
        from stat_manager.portable_backup import read_manifest
        assert read_manifest(z.read('manifest.json'))['queue']==['11']
    store.close()
