"""Portable DSM database snapshots. No application settings or credentials."""
from contextlib import closing
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import shutil
import sqlite3
import tempfile
from zipfile import ZipFile, ZIP_DEFLATED

from observer_assist.database_directory import ACTIVE, PENDING, _copy_database, _sync
from .final_queue import match_ids

DB = 'history.sqlite3'
MANIFEST = 'manifest.json'
PENDING_RESTORE = 'portable_restore'
FORMAT = 'deadlock-stat-manager'
MAX_MANIFEST = 1024 * 1024


def digest(path):
    result = sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            result.update(block)
    return result.hexdigest()


def validate_database(path):
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro', uri=True)) as db:
        db.execute('PRAGMA trusted_schema=OFF')
        if db.execute('PRAGMA user_version').fetchone()[0] != 7:
            raise ValueError('Неподдерживаемая версия базы DSM.')
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not {'matches','tournaments','tournament_matches','player_results','match_intake_context'} <= tables:
            raise ValueError('Архив не содержит базу DSM.')
        if db.execute('PRAGMA quick_check').fetchall() != [('ok',)]:
            raise ValueError('База данных повреждена.')


def read_manifest(raw):
    if len(raw) > MAX_MANIFEST:
        raise ValueError('Слишком большой манифест архива.')
    data = json.loads(raw)
    if not isinstance(data, dict) or data.get('format') != FORMAT or data.get('version') != 1:
        raise ValueError('Неподдерживаемый формат архива DSM.')
    queue = data.get('queue')
    if not isinstance(queue, list) or any(not isinstance(x,str) for x in queue):
        raise ValueError('Некорректная очередь Match ID.')
    if list(match_ids('\n'.join(queue))) != queue:
        raise ValueError('Некорректная очередь Match ID.')
    return data


def create_backup(database, destination, queue):
    database, destination = Path(database).resolve(), Path(destination).resolve()
    if not database.is_file() or destination == database:
        raise ValueError('Укажите отдельный файл архива.')
    with tempfile.TemporaryDirectory(prefix='.dsm-backup-', dir=destination.parent) as folder:
        snapshot = Path(folder) / DB
        _copy_database(database, snapshot)
        validate_database(snapshot)
        with closing(sqlite3.connect(snapshot)) as db:
            # Include only the explicit queue, with the frozen context stored
            # inside SQLite. Discard transient per-PC broadcast cursors.
            db.execute('DELETE FROM broadcast_source_cursor')
            db.execute('DELETE FROM broadcast_match_cursor')
            db.commit()
            registered={r[0] for r in db.execute('SELECT match_id FROM match_intake_context')}
        # Never resurrect an intentionally removed (but still archived) ID.
        # Queue membership is the explicit list captured at the operator click.
        queue=[ident for ident in match_ids('\n'.join(queue)) if ident in registered]
        manifest = {'format':FORMAT,'version':1,'created_at':datetime.now(timezone.utc).isoformat(),
                    'queue':queue, 'sha256':digest(snapshot)}
        raw = json.dumps(manifest,ensure_ascii=False).encode()
        read_manifest(raw)
        archive = Path(folder) / 'backup.zip'
        with ZipFile(archive,'w',compression=ZIP_DEFLATED) as output:
            output.writestr(MANIFEST,raw)
            output.write(snapshot,DB)
        archive.replace(destination)
    return destination


def restore_backup(archive, destination):
    target = Path(destination).resolve()
    if target.exists() and (not target.is_dir() or any(target.iterdir())):
        raise ValueError('Выберите отдельную пустую папку. Существующие файлы не будут заменены.')
    target.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.dsm-restore-',dir=target.parent) as folder:
        stage = Path(folder) / 'data'
        stage.mkdir()
        with ZipFile(archive) as source:
            if sorted(source.namelist()) != sorted((MANIFEST,DB)):
                raise ValueError('Некорректный состав архива DSM.')
            if source.getinfo(MANIFEST).file_size > MAX_MANIFEST:
                raise ValueError('Слишком большой манифест архива.')
            raw = source.read(MANIFEST)
            manifest = read_manifest(raw)
            with source.open(DB) as stream, (stage/DB).open('xb') as output:
                shutil.copyfileobj(stream,output,1024*1024)
        if digest(stage/DB) != manifest.get('sha256'):
            raise ValueError('Контрольная сумма базы не совпадает.')
        validate_database(stage/DB)
        (stage/MANIFEST).write_bytes(raw)
        if target.exists():
            target.rmdir()
        stage.rename(target)
    return target


def schedule_restore(settings, directory):
    previous=settings.value(PENDING_RESTORE,'',type=str)
    settings.setValue(PENDING_RESTORE,str(directory))
    try:
        settings.sync()
    except OSError:
        if previous:
            settings.setValue(PENDING_RESTORE,previous)
        else:
            settings.remove(PENDING_RESTORE)
        raise


def apply_restore(settings, storage):
    """Activate only a fully validated copy on next start; leave old DB alone."""
    pending = settings.value(PENDING_RESTORE,'',type=str)
    if not pending:
        return
    target = Path(pending).resolve()
    manifest = read_manifest((target/MANIFEST).read_bytes())
    validate_database(target/DB)
    if digest(target/DB) != manifest.get('sha256'):
        raise ValueError('Восстановленная база была изменена до подключения.')
    old_data = dict(settings.data)
    old_active = storage.settings.value(ACTIVE,'',type=str)
    old_pending = storage.pending
    try:
        # Both writes are completed before opening SQLite. If either fails,
        # keep the original settings and retry on the next start.
        settings.setValue('final_match_ids','\n'.join(manifest['queue']))
        settings.setValue('capture_tournament_id',0)
        settings.setValue('season','')
        settings.setValue('hud_source_contexts',{})
        settings.setValue('cloud_bindings',[])
        storage.settings.setValue(ACTIVE,str(target))
        storage.settings.remove(PENDING)
        _sync(storage.settings)
        settings.remove(PENDING_RESTORE)
        settings.sync()
    except OSError:
        settings.data = old_data
        if old_active:
            storage.settings.setValue(ACTIVE,old_active)
        else:
            storage.settings.remove(ACTIVE)
        if old_pending:
            storage.settings.setValue(PENDING,old_pending)
        else:
            storage.settings.remove(PENDING)
        _sync(storage.settings)
        settings.sync()
        raise
    storage.current = target
    storage.configured = True
