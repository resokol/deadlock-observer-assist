"""Operator-owned corrections to the local history projection.

The final-match archive and Gold payloads are authoritative evidence and not
editable here. Every successful local correction has a full SQLite backup.
"""
from contextlib import contextmanager
from datetime import datetime, timezone
from math import isfinite
from uuid import uuid4
import sqlite3
import json


_UNSET = object()
_GOLD = 'Данные получены из HUD Gold. Измените их в исходном HUD и повторите импорт.'
_LOCAL_GOLD = 'Локальная правка DSM. Исходные данные HUD Gold не изменяются и не перезаписывают эту правку.'
_SYNCED = 'Результат отправлен или ожидает отправки в Main. Измените его в исходном HUD.'
_RECEIPTED = 'Локальная правка DSM. Отправленный результат и подтверждение Main не изменяются; повторной отправки не будет.'
_READONLY = 'Архив исходного наблюдения. Для изменения используйте подтверждённую запись матча.'


def _text(value, *, empty=False):
    if not isinstance(value, str) or (not empty and not value.strip()):
        raise ValueError('Введите непустое название или имя.')
    return value.strip()


def _metric(value):
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (float, int)) or not isfinite(value) or value < 0:
        raise ValueError('Показатель должен быть неотрицательным числом или пустым.')
    return value


class DatabaseEditor:
    """Mixin for HistoryStore; all writes are parameterized and atomic."""

    def _gold_match_owned(self, match_id):
        """Gold tournament registration alone is not a confirmed match."""
        if self._db.execute('SELECT 1 FROM hud_gold_history WHERE match_id=?', (match_id,)).fetchone():
            return True
        row = self._db.execute("""
            SELECT g.payload FROM tournament_matches m JOIN hud_gold_tournaments g ON g.local_id=m.tournament_id
            WHERE m.match_id=?""", (match_id,)).fetchone()
        return bool(row and any(str(m['id']) == match_id for m in json.loads(row['payload']).get('matches', [])))

    def _authoritative_match(self, match_id):
        return self._gold_match_owned(match_id) or bool(self._db.execute(
            'SELECT 1 FROM tournament_result_outbox WHERE match_id=? AND receipt IS NOT NULL', (match_id,)).fetchone())

    def _match_source_lock(self, match_id):
        outbox = self._db.execute('SELECT receipt FROM tournament_result_outbox WHERE match_id=?', (match_id,)).fetchone()
        if outbox:
            return _RECEIPTED if outbox['receipt'] is not None else _SYNCED
        return _GOLD if self._gold_match_owned(match_id) else ''

    def match_edit_status(self, match_id):
        with self._lock:
            match_id = str(match_id)
            row = self._db.execute('SELECT final FROM matches WHERE match_id=?', (match_id,)).fetchone()
            reason = self._match_source_lock(match_id) if row else 'Матч не найден.'
            local_gold = reason in (_GOLD, _RECEIPTED)
            corrected = bool(self._db.execute('SELECT 1 FROM history_gold_corrections WHERE match_id=?',
                                              (match_id,)).fetchone())
            if self._db.execute('''SELECT 1 FROM tournament_matches tm
                    JOIN history_hidden_tournaments ht USING(tournament_id) WHERE tm.match_id=?''', (match_id,)).fetchone():
                return {'editable': False, 'deletable': False, 'deleteMode': None, 'hidden': True,
                        'restorable': False, 'localCorrection': local_gold, 'corrected': corrected,
                        'reason': 'Матч скрыт вместе с турниром. Сначала восстановите турнир.'}
            hidden = self._db.execute("SELECT 1 FROM history_local_changes WHERE match_id=? AND action='hidden' "
                                      "UNION ALL SELECT 1 FROM history_cleared_matches WHERE match_id=?",
                                      (match_id, match_id)).fetchone()
            if hidden:
                return {'editable': False, 'deletable': False, 'deleteMode': None, 'hidden': True,
                        'restorable': True, 'localCorrection': local_gold, 'corrected': corrected,
                        'reason': 'Матч скрыт из локальной статистики.'}
            deletable = bool(row) and reason != _SYNCED
            mode = 'hide' if deletable else None
            # Do not freeze a running match mid-game. Completion can be marked
            # through the existing explicit result workflow (or source).
            if row and reason != _SYNCED and not row['final']:
                reason = 'Промежуточный снимок — финал сохранится после окончания матча.'
            elif reason == _GOLD:
                reason = _LOCAL_GOLD
            return {'editable': bool(row and row['final'] and reason != _SYNCED),
                    'deletable': deletable, 'deleteMode': mode, 'localCorrection': local_gold,
                    'corrected': corrected, 'hidden': False, 'restorable': False, 'reason': reason}

    def tournament_edit_status(self, tournament_id):
        with self._lock:
            exists = bool(self._db.execute('SELECT 1 FROM tournaments WHERE id=?', (tournament_id,)).fetchone())
            hidden = bool(self._db.execute('SELECT 1 FROM history_hidden_tournaments WHERE tournament_id=?', (tournament_id,)).fetchone())
            pending = bool(self._db.execute('''SELECT 1 FROM tournament_matches tm
                JOIN tournament_result_outbox o USING(match_id)
                WHERE tm.tournament_id=? AND o.receipt IS NULL''', (tournament_id,)).fetchone())
            mapped = self._db.execute('SELECT source_id FROM hud_gold_tournaments WHERE local_id=?',
                                      (tournament_id,)).fetchone()
            if mapped and not pending:
                pending = any(json.loads(row['request']).get('tournamentId') == mapped['source_id']
                              for row in self._db.execute('SELECT request FROM tournament_result_outbox WHERE receipt IS NULL'))
            count = self._db.execute('''SELECT COUNT(*) FROM tournament_matches tm WHERE tm.tournament_id=?
                AND NOT EXISTS(SELECT 1 FROM history_local_changes c WHERE c.match_id=tm.match_id AND c.action='hidden')
                AND NOT EXISTS(SELECT 1 FROM history_cleared_matches c WHERE c.match_id=tm.match_id)''',
                (tournament_id,)).fetchone()[0]
            if not exists:
                reason = 'Турнир не найден.'
            elif hidden:
                reason = 'Турнир удалён локально. Его можно восстановить.'
            elif pending:
                reason = 'В турнире есть результат, ожидающий отправки в Main. Завершите синхронизацию.'
            elif self._db.execute('SELECT 1 FROM hud_gold_tournaments WHERE local_id=?', (tournament_id,)).fetchone():
                reason = 'Составы берутся из HUD Gold. Очистка и удаление действуют только в DSM.'
            elif self._db.execute('''SELECT 1 FROM tournament_matches m JOIN tournament_result_outbox o USING(match_id)
                                         WHERE m.tournament_id=?''', (tournament_id,)).fetchone():
                reason = 'Результаты связаны с Main. Очистка и удаление действуют только в DSM.'
            else:
                reason = 'Турниры, команды и составы редактируются в HUD Manager.'
            return {'editable': exists and not reason, 'reason': reason,
                    'deletable': exists and not hidden and not pending,
                    'clearable': exists and not hidden and not pending and count > 0,
                    'restorable': hidden, 'hidden': hidden, 'visibleMatches': count if not hidden else 0}

    def database_records(self, kind):
        """Detached, human-facing rows from one coherent local database view."""
        with self._lock:
            if kind in ('matches', 'players'):
                rows = []
                for match in self.matches(include_incomplete=True, include_hidden=kind == 'matches'):
                    status = self.match_edit_status(match['match_id'])
                    if kind == 'matches':
                        rows.append({**match, **status})
                    else:
                        rows.extend({**p, 'match_id': match['match_id'], 'tournament': match['tournament'],
                                     **status, 'deletable': status['editable']} for p in match['players'])
                return rows
            if kind == 'unidentified':
                return [{**p['player'], 'match_id': p['matchId'], 'identity': p['identity'],
                         'confirmed_identity': p['confirmedIdentity'], 'editable': False, 'reason': _READONLY}
                        for p in self.unidentified_results()]
            if kind not in ('tournaments', 'teams', 'rosters'):
                raise ValueError('Неизвестный раздел базы данных.')
            rows = []
            for tournament in self.tournaments(include_hidden=kind == 'tournaments'):
                tid = tournament['id']
                status = self.tournament_edit_status(tid)
                if kind == 'tournaments':
                    rows.append({**tournament, **status})
                    continue
                for team in self.tournament_teams(tid):
                    context = {'tournament': tournament['name'], 'tournament_id': tid, **status, 'deletable': False}
                    if kind == 'teams':
                        rows.append({**team, **context})
                    else:
                        rows.extend({'account_id': account, 'team_id': team['id'], 'team_name': team['name'],
                                     **context} for account in team['accounts'])
            return rows

    @staticmethod
    def _require_editable(status):
        if not status['editable']:
            raise ValueError(status['reason'])

    @contextmanager
    def _edit_transaction(self, confirmed):
        if confirmed is not True:
            raise ValueError('Подтвердите изменение базы данных.')
        with self._lock, self._db:
            self._db.execute('BEGIN IMMEDIATE')
            yield
            if self._db.execute('PRAGMA foreign_key_check').fetchone() is not None:
                raise ValueError('Нарушена целостность базы данных; изменения отменены.')

    def _edit_backup(self):
        """Backup the pre-edit, committed SQLite snapshot incl. WAL, while the
        write reservation prevents any other writer racing the correction."""
        directory = self.path.parent / 'history-backups'
        stamp = datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')
        path = directory / f'{self.path.stem}-{stamp}-{uuid4().hex[:12]}.sqlite3'
        # A second read-only connection accesses the last committed snapshot;
        # calling backup on our active BEGIN IMMEDIATE connection would block.
        try:
            directory.mkdir(parents=True, exist_ok=True)
            source = sqlite3.connect(self.path.resolve().as_uri() + '?mode=ro', uri=True, timeout=10)
            try:
                target = sqlite3.connect(path)
                try:
                    source.backup(target)
                    if target.execute('PRAGMA quick_check').fetchone()[0] != 'ok':
                        raise ValueError('Не удалось проверить резервную копию.')
                finally:
                    target.close()
            finally:
                source.close()
        except (OSError, sqlite3.Error, ValueError) as exc:
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass
            raise ValueError('Не удалось создать резервную копию. Изменения отменены.') from exc
        return str(path)

    def _mark_local_change(self, match_id, action='edited'):
        self._db.execute('''INSERT INTO history_local_changes VALUES (?,?,?)
            ON CONFLICT(match_id) DO UPDATE SET action=excluded.action, changed_at=excluded.changed_at''',
            (str(match_id), action, datetime.now(timezone.utc).timestamp()))

    def _remember_gold_projection(self, match_id):
        """Retain the pre-correction row and registered source links once.

        A later explicit account resolution changes only the local match row,
        not the HUD roster identity or original measurements. Slots are
        immutable during local edits and anchor the source-player link.
        """
        if not self._authoritative_match(match_id) or self._db.execute(
                'SELECT 1 FROM history_gold_corrections WHERE match_id=?', (match_id,)).fetchone():
            return
        original = dict(self._db.execute('SELECT * FROM matches WHERE match_id=?', (match_id,)).fetchone())
        rows = self._db.execute('''SELECT r.*,p.account_id FROM player_results r
            JOIN players p USING(identity) WHERE match_id=? ORDER BY side,slot''', (match_id,)).fetchall()
        source_ids = {row['identity']: row['source_id'] for row in self._db.execute('''
            SELECT gp.identity,gp.source_id FROM tournament_matches tm
            JOIN hud_gold_tournaments gt ON gt.local_id=tm.tournament_id
            JOIN hud_gold_players gp ON gp.tournament_id=gt.source_id WHERE tm.match_id=?''', (match_id,))}
        payload = {'match': original, 'players': [
            {**dict(row), 'sourcePlayerId': source_ids.get(row['identity'])} for row in rows]}
        self._db.execute('INSERT INTO history_gold_corrections VALUES (?,?)',
                         (match_id, json.dumps(payload, ensure_ascii=False, allow_nan=False)))

    def edit_match(self, match_id, *, season=_UNSET, duration_seconds=_UNSET,
                   winning_side=_UNSET, confirmed=False):
        match_id = str(match_id)
        updates = {}
        if season is not _UNSET:
            updates['season'] = _text(season, empty=True)
        if duration_seconds is not _UNSET:
            updates['duration_seconds'] = _metric(duration_seconds)
        if winning_side is not _UNSET:
            if winning_side is not None and (type(winning_side) is not int or winning_side not in (2, 3)):
                raise ValueError('Выберите корректного победителя.')
            updates['winning_side'] = winning_side
        with self._edit_transaction(confirmed):
            self._require_editable(self.match_edit_status(match_id))
            before = self._db.execute('SELECT * FROM matches WHERE match_id=?', (match_id,)).fetchone()
            if 'winning_side' in updates and before['winning_side'] != winning_side:
                updates['result_source'] = 'operator'
            backup = self._edit_backup()
            self._remember_gold_projection(match_id)
            if updates:
                fields = ', '.join(f'{field}=?' for field in updates)
                self._db.execute(f'UPDATE matches SET {fields} WHERE match_id=?', (*updates.values(), match_id))
            if duration_seconds is not _UNSET:
                # Recompute the derived rate only when the duration actually
                # changed. A cleared duration cannot establish the rate.
                if duration_seconds != before['duration_seconds']:
                    self._db.execute('''UPDATE player_results SET souls_per_minute=CASE WHEN ? > 0 AND souls IS NOT NULL
                        THEN 60.0*souls/? ELSE NULL END WHERE match_id=?''',
                        (duration_seconds, duration_seconds, match_id))
            self._mark_local_change(match_id)
        return {'backupPath': backup, 'affected': 1}

    def _player_row(self, match_id, identity):
        before = self._db.execute('''SELECT r.*,p.account_id FROM player_results r JOIN players p USING(identity)
            WHERE r.match_id=? AND r.identity=?''', (match_id, identity)).fetchone()
        if not before:
            raise ValueError('Игрок не найден в этом матче.')
        return before

    def edit_player_result(self, match_id, identity, *, name=_UNSET, account_id=_UNSET,
                           hero_id=_UNSET, metrics=None, confirmed=False):
        from .history import METRICS, _account
        match_id = str(match_id)
        updates = {}
        if name is not _UNSET:
            updates['name'] = _text(name)
        if hero_id is not _UNSET:
            if hero_id is not None and (isinstance(hero_id, bool) or not str(hero_id).isdecimal() or not 0 < int(hero_id) <= 0xffffffff):
                raise ValueError('Некорректный ID героя.')
            updates['hero_id'] = str(hero_id) if hero_id is not None else None
        for field, value in (metrics or {}).items():
            if field not in METRICS:
                raise ValueError('Неизвестный показатель игрока.')
            updates[field] = _metric(value)
        with self._edit_transaction(confirmed):
            self._require_editable(self.match_edit_status(match_id))
            before = self._player_row(match_id, identity)
            if account_id not in (_UNSET, None, ''):
                raw = str(account_id).strip()
                account = _account({'steamId64' if len(raw) == 17 else 'accountId': raw})
                if not account:
                    raise ValueError('Введите корректный Steam Account ID или SteamID64.')
                if before['account_id'] and account != before['account_id']:
                    raise ValueError('Подтверждённый Steam ID нельзя заменить другим аккаунтом.')
                target = 'account:' + account
                if target != identity and self._db.execute('SELECT 1 FROM player_results WHERE match_id=? AND identity=?',
                                                           (match_id, target)).fetchone():
                    raise ValueError('Этот Steam-аккаунт уже присутствует в данном матче.')
            else:
                account, target = before['account_id'], identity
            backup = self._edit_backup()
            self._remember_gold_projection(match_id)
            corrected_name = updates.get('name', before['name'])
            if target != identity:
                # Explicit account resolution never joins by nickname; an
                # existing participant from a different match can be linked.
                stamp = self._db.execute('SELECT last_observed FROM matches WHERE match_id=?', (match_id,)).fetchone()[0]
                self._db.execute('''INSERT INTO players VALUES (?,?,?,?) ON CONFLICT(identity) DO NOTHING''',
                                 (target, account, corrected_name, stamp))
                self._db.execute('INSERT OR IGNORE INTO nicknames SELECT ?,name FROM nicknames WHERE identity=?',
                                 (target, identity))
                self._db.execute('UPDATE player_results SET identity=? WHERE match_id=? AND identity=?',
                                 (target, match_id, identity))
            if 'souls' in updates and 'souls_per_minute' not in updates:
                duration = self._db.execute('SELECT duration_seconds FROM matches WHERE match_id=?', (match_id,)).fetchone()[0]
                souls = updates['souls']
                updates['souls_per_minute'] = 60 * souls / duration if duration and souls is not None else None
            if updates:
                fields = ', '.join(f'{field}=?' for field in updates)
                self._db.execute(f'UPDATE player_results SET {fields} WHERE match_id=? AND identity=?',
                                 (*updates.values(), match_id, target))
            if 'name' in updates or target != identity:
                self._db.execute('INSERT OR IGNORE INTO nicknames VALUES(?,?)', (target, corrected_name))
                # Correct only the latest known appearance. Historical edits
                # must not replace a more recent confirmed display name.
                stamp = self._db.execute('SELECT last_observed FROM matches WHERE match_id=?', (match_id,)).fetchone()[0]
                self._db.execute('UPDATE players SET name=? WHERE identity=? AND last_seen<=?', (corrected_name, target, stamp))
            self._mark_local_change(match_id)
            self._detect_match_teams(match_id)
        return {'backupPath': backup, 'affected': 1, 'identity': target}

    def delete_player_result(self, match_id, identity, *, confirmed=False):
        match_id = str(match_id)
        with self._edit_transaction(confirmed):
            self._require_editable(self.match_edit_status(match_id))
            self._player_row(match_id, identity)
            if self._db.execute('SELECT COUNT(*) FROM player_results WHERE match_id=?', (match_id,)).fetchone()[0] <= 1:
                raise ValueError('Последнего игрока нельзя убрать отдельно. Удалите весь матч.')
            backup = self._edit_backup()
            self._remember_gold_projection(match_id)
            self._db.execute('DELETE FROM player_results WHERE match_id=? AND identity=?', (match_id, identity))
            self._mark_local_change(match_id)
            self._detect_match_teams(match_id)
        return {'backupPath': backup, 'affected': 1}

    def delete_match(self, match_id, *, confirmed=False):
        match_id = str(match_id)
        with self._edit_transaction(confirmed):
            status = self.match_edit_status(match_id)
            if not status['deletable']:
                raise ValueError(status['reason'])
            backup = self._edit_backup()
            # All removals are local and recoverable; keep a separate marker
            # so prior native/Gold corrections and source links stay intact.
            self._db.execute('INSERT INTO history_cleared_matches VALUES (?,?)',
                             (match_id, datetime.now(timezone.utc).timestamp()))
        return {'backupPath': backup, 'affected': 1, 'mode': 'hide'}

    def restore_hidden_match(self, match_id, *, confirmed=False):
        from observer_assist.match_lifecycle import VERIFIED_END
        match_id = str(match_id)
        with self._lock:
            archive = None
            with self._edit_transaction(confirmed):
                if not self.match_edit_status(match_id).get('restorable'):
                    raise ValueError('Матч не скрыт из локальной статистики.')
                backup = self._edit_backup()
                self._db.execute('DELETE FROM history_cleared_matches WHERE match_id=?', (match_id,))
                if self._db.execute('SELECT 1 FROM history_gold_corrections WHERE match_id=?', (match_id,)).fetchone():
                    self._mark_local_change(match_id)
                else:
                    self._db.execute("DELETE FROM history_local_changes WHERE match_id=? AND action='hidden'", (match_id,))
                row = self._db.execute('SELECT final FROM matches WHERE match_id=?', (match_id,)).fetchone()
                if (row and not row['final'] and not self._authoritative_match(match_id)
                        and not self._db.execute('SELECT 1 FROM history_local_changes WHERE match_id=?',
                                                 (match_id,)).fetchone()):
                    saved = self._db.execute('SELECT observed_at,payload FROM hud_final_matches WHERE match_id=?',
                                             (match_id,)).fetchone()
                    if saved:
                        snapshot = json.loads(saved['payload'])
                        if (snapshot.get('matchEnded') is True and snapshot.get('final') is True
                                and snapshot.get('finalEvidence') == VERIFIED_END):
                            archive = snapshot, saved['observed_at']
            if archive:
                try:
                    self.record_match(archive[0], observed_at=archive[1])
                except (ValueError, sqlite3.Error, OSError):
                    # Restore can be retried using the same verified archive.
                    # Keep the record suppressed if replay cannot complete.
                    with self._db:
                        self._db.execute('INSERT OR IGNORE INTO history_cleared_matches VALUES (?,?)',
                                         (match_id, datetime.now(timezone.utc).timestamp()))
                    raise
        return {'backupPath': backup, 'affected': 1}

    def edit_tournament(self, tournament_id, name, *, confirmed=False):
        name = _text(name)
        with self._edit_transaction(confirmed):
            self._require_editable(self.tournament_edit_status(tournament_id))
            if self._db.execute('SELECT 1 FROM tournaments WHERE id<>? AND name=? COLLATE NOCASE',
                                (tournament_id, name)).fetchone():
                raise ValueError('Турнир с таким названием уже существует.')
            backup = self._edit_backup()
            self._db.execute('UPDATE tournaments SET name=? WHERE id=?', (name, tournament_id))
        return {'backupPath': backup, 'affected': 1}

    def _team(self, tournament_id, team_id):
        row = self._db.execute('SELECT * FROM tournament_teams WHERE tournament_id=? AND id=?',
                               (tournament_id, team_id)).fetchone()
        if not row:
            raise ValueError('Команда не найдена в этом турнире.')
        return row

    def edit_team(self, tournament_id, team_id, name, accounts, *, confirmed=False):
        from .history import _account
        name = _text(name)
        normalized = set()
        for value in accounts:
            raw = str(value).strip()
            account = _account({'steamId64' if len(raw) == 17 else 'accountId': raw})
            if not account:
                raise ValueError('Введите корректный Steam Account ID или SteamID64.')
            normalized.add(account)
        with self._edit_transaction(confirmed):
            self._require_editable(self.tournament_edit_status(tournament_id))
            self._team(tournament_id, team_id)
            if any(t['id'] != team_id and normalized.intersection(t['accounts']) for t in self._tournament_teams(tournament_id)):
                raise ValueError('Steam-аккаунт уже зарегистрирован в другой команде турнира.')
            if self._db.execute('SELECT 1 FROM tournament_teams WHERE tournament_id=? AND id<>? AND name=? COLLATE NOCASE',
                                (tournament_id, team_id, name)).fetchone():
                raise ValueError('Команда с таким названием уже существует.')
            backup = self._edit_backup()
            self._db.execute('UPDATE tournament_teams SET name=? WHERE id=?', (name, team_id))
            for entry in self._db.execute('SELECT account_id FROM tournament_sheet_rosters WHERE team_id=? AND account_id IS NOT NULL',(team_id,)).fetchall():
                if entry['account_id'] not in normalized:
                    self._db.execute('DELETE FROM tournament_sheet_rosters WHERE team_id=? AND account_id=?',(team_id,entry['account_id']))
            self._db.execute('DELETE FROM tournament_rosters WHERE team_id=?', (team_id,))
            self._db.executemany('INSERT INTO tournament_rosters VALUES (?,?,?)',
                                 ((tournament_id, team_id, account) for account in sorted(normalized)))
            # Preserve historical explicit assignments, and only resolve
            # pairs still undetermined, like the existing roster editor.
            for row in self._db.execute('''SELECT match_id FROM tournament_matches WHERE tournament_id=?
                    AND manual=0 AND amber_team_id IS NULL''', (tournament_id,)).fetchall():
                self._detect_match_teams(row['match_id'])
        return {'backupPath': backup, 'affected': 1}

    def delete_team(self, tournament_id, team_id, *, confirmed=False):
        with self._edit_transaction(confirmed):
            self._require_editable(self.tournament_edit_status(tournament_id))
            self._team(tournament_id, team_id)
            backup = self._edit_backup()
            count = self._db.execute('''UPDATE tournament_matches SET manual=1,
                amber_team_id=CASE WHEN amber_team_id=? THEN NULL ELSE amber_team_id END,
                sapphire_team_id=CASE WHEN sapphire_team_id=? THEN NULL ELSE sapphire_team_id END
                WHERE tournament_id=? AND (amber_team_id=? OR sapphire_team_id=?)''',
                (team_id, team_id, tournament_id, team_id, team_id)).rowcount
            self._db.execute('DELETE FROM tournament_rosters WHERE team_id=?', (team_id,))
            self._db.execute('DELETE FROM tournament_teams WHERE id=?', (team_id,))
        return {'backupPath': backup, 'affected': count + 1}

    def delete_tournament(self, tournament_id, *, confirmed=False):
        """Delete from the local workspace, keeping source links recoverable."""
        with self._edit_transaction(confirmed):
            status = self.tournament_edit_status(tournament_id)
            if not status['deletable']:
                raise ValueError(status['reason'] or 'Турнир нельзя удалить.')
            backup = self._edit_backup()
            self._db.execute('INSERT INTO history_hidden_tournaments VALUES (?,?)',
                             (tournament_id, datetime.now(timezone.utc).timestamp()))
        return {'backupPath': backup, 'affected': status['visibleMatches'] + 1}

    def clear_all_results(self, *, confirmed=False, keep_matches=()):
        """Reversible local reset, preserving all source evidence and rosters."""
        with self._edit_transaction(confirmed):
            backup = self._edit_backup()
            keep = tuple(str(v) for v in keep_matches)
            exclusion = ' AND match_id NOT IN (' + ','.join('?' for _ in keep) + ')' if keep else ''
            count = self._db.execute("""INSERT OR IGNORE INTO history_cleared_matches
                SELECT match_id,? FROM matches WHERE
                NOT EXISTS(SELECT 1 FROM history_local_changes c WHERE c.match_id=matches.match_id AND c.action='hidden')""" + exclusion,
                (datetime.now(timezone.utc).timestamp(), *keep)).rowcount
        return {'backupPath': backup, 'affected': count}

    def clear_tournament_results(self, tournament_id, *, confirmed=False):
        """Hide existing match records; future matches and roster remain active."""
        with self._edit_transaction(confirmed):
            status = self.tournament_edit_status(tournament_id)
            if not status['clearable']:
                raise ValueError(status['reason'] or 'Нет результатов для очистки.')
            backup = self._edit_backup()
            count = self._db.execute('''INSERT OR IGNORE INTO history_cleared_matches
                    SELECT tm.match_id,? FROM tournament_matches tm WHERE tm.tournament_id=?
                    AND NOT EXISTS(SELECT 1 FROM history_local_changes c WHERE c.match_id=tm.match_id AND c.action='hidden')''',
                    (datetime.now(timezone.utc).timestamp(), tournament_id)).rowcount
        return {'backupPath': backup, 'affected': count}

    def restore_hidden_tournament(self, tournament_id, *, confirmed=False):
        with self._edit_transaction(confirmed):
            if not self.tournament_edit_status(tournament_id)['restorable']:
                raise ValueError('Турнир не удалён локально.')
            backup = self._edit_backup()
            self._db.execute('DELETE FROM history_hidden_tournaments WHERE tournament_id=?', (tournament_id,))
        return {'backupPath': backup, 'affected': 1}
