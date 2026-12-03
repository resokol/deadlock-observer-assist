"""Narrow, explicitly confirmed tournament result exchange (not database access)."""
from copy import deepcopy
from http.client import HTTPConnection, HTTPException
import json
import math
import os
from pathlib import Path
import re
from threading import RLock
from uuid import uuid4

from .hud_sync import lan_address, is_pairing_code, TIMEOUT, TOKEN_HEADER
from .tournaments import confirmed_player_extras, confirmed_team_extras

CONTEXT_PATH = '/tournament/context'
RESULT_PATH = '/tournament/result'
MAX_RESULT_BYTES = 64 * 1024
_PLAYER_FIELDS = ('name', '_accountId', 'accountId', 'heroId', 'hero', 'lane', 'heroDamage', 'souls',
                  'kills', 'deaths', 'assists', 'accuracy', 'headshotRate')


def _match_id(value):
    if isinstance(value, bool) or not re.fullmatch(r'[0-9]{1,20}', str(value)) or not int(value):
        raise ValueError('Нет действительного ID матча.')
    return str(int(value))


def _identifier(value):
    if not isinstance(value, str) or not re.fullmatch(r'[0-9a-f]{32}', value):
        raise ValueError('Некорректный ID турнира, команды или записи.')
    return value


def _encode(value):
    result = json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False, separators=(',', ':')).encode('utf-8')
    if len(result) > MAX_RESULT_BYTES:
        raise ValueError('Слишком большой результат матча.')
    return result


def normalize_snapshot(snapshot):
    """Select only fields used by TournamentStore; no raw archive or unrelated telemetry."""
    if not isinstance(snapshot, dict):
        raise ValueError('Нет данных матча.')
    clock = snapshot.get('gameClock')
    if clock is not None and (not isinstance(clock, str) or len(clock) > 20):
        raise ValueError('Некорректное время матча.')
    teams = snapshot.get('teams')
    if not isinstance(teams, list) or len(teams) != 2:
        raise ValueError('Нет состава обеих сторон матча.')
    output = {'matchId': _match_id(snapshot.get('matchId')), 'gameClock': clock, 'teams': []}
    seen = set()
    for team in teams:
        if not isinstance(team, dict) or type(team.get('side')) is not int or team['side'] not in (2, 3) or team['side'] in seen:
            raise ValueError('Некорректная сторона матча.')
        side = team['side']; seen.add(side)
        players = team.get('players')
        if not isinstance(players, list) or not 1 <= len(players) <= 6:
            raise ValueError('Нет состава обеих сторон матча.')
        selected = []
        for player in players:
            if not isinstance(player, dict) or not isinstance(player.get('name'), str) or not 1 <= len(player['name']) <= 120:
                raise ValueError('Некорректный игрок матча.')
            row = {}
            for key in _PLAYER_FIELDS:
                value = player.get(key)
                if value is None:
                    continue
                if ((type(value) is str and len(value) <= 120) or
                        (type(value) in (int, float) and abs(value) <= 10**20 and math.isfinite(value))):
                    row[key] = value
                else:
                    raise ValueError('Некорректная статистика игрока.')
            extras = confirmed_player_extras(player)
            # Legacy request fingerprints must survive upgrades. heroName is
            # derived during record() if a legacy request only supplied hero.
            if 'heroName' not in player:
                extras.pop('heroName', None)
            row.update(extras)
            selected.append(row)
        output['teams'].append({'side': side, 'players': selected, **confirmed_team_extras(team)})
    output['teams'].sort(key=lambda item: item['side'])
    return output


def validate_request(request):
    keys = {'requestId', 'tournamentId', 'left', 'right', 'matchId', 'winner', 'confirmed', 'snapshot'}
    if not isinstance(request, dict) or set(request) != keys or request['confirmed'] is not True:
        raise ValueError('Требуется явное подтверждение результата.')
    for key in ('requestId', 'tournamentId', 'left', 'right'):
        _identifier(request[key])
    if request['left'] == request['right'] or type(request['winner']) is not int or request['winner'] not in (2, 3):
        raise ValueError('Выберите две разные команды и победителя.')
    snap = normalize_snapshot(request['snapshot'])
    if _match_id(request['matchId']) != request['matchId'] or snap['matchId'] != request['matchId'] or snap != request['snapshot']:
        raise ValueError('ID матча или данные результата не совпадают.')
    _encode(request)
    return request


def build_request(context, winner, snapshot):
    """Create immutable request identity only after the operator chose a winner."""
    return validate_request({'requestId': uuid4().hex, 'tournamentId': context['tournamentId'],
                             'left': context['teams'][0]['id'], 'right': context['teams'][1]['id'],
                             'matchId': context['matchId'], 'winner': winner, 'confirmed': True,
                             'snapshot': normalize_snapshot(snapshot)})


class TournamentResultService:
    def __init__(self, store, changed, failed=None):
        self._store, self._changed, self._failed = store, changed, failed
        self._context = None
        self._lock = RLock()

    def set_context(self, tournament, left, right, match_id):
        """Call from the authoritative HUD UI thread, never read Qt objects on HTTP threads."""
        context = None
        if tournament and left and right and left != right and match_id:
            names = {t['id']: t['name'] for t in tournament['teams'] if not t.get('archived')}
            if left in names and right in names:
                try:
                    context = {'tournamentId': tournament['id'], 'tournamentName': tournament['name'],
                               'matchId': _match_id(match_id), 'teams': [
                        {'side': 2, 'id': left, 'name': names[left]}, {'side': 3, 'id': right, 'name': names[right]}]}
                except ValueError:
                    pass
        with self._lock:
            self._context = context

    def context(self):
        with self._lock:
            if self._context is None:
                raise ValueError('Main: выберите турнир, команды и активный матч.')
            return deepcopy(self._context)

    def submit(self, request):
        request = validate_request(request)
        with self._lock:
            receipt = self._store.confirmed_receipt(request)
            if receipt is not None:
                return receipt
            if not self._store.has_pending_request(request):
                context = self.context()
                if (request['tournamentId'], request['left'], request['right'], request['matchId']) != (
                        context['tournamentId'], context['teams'][0]['id'], context['teams'][1]['id'], context['matchId']):
                    raise ValueError('Турнир, команды или ID матча изменились на Main. Обновите контекст.')
            try:
                receipt, created = self._store.record_confirmed_result(request)
            except Exception:
                if self._failed is not None:
                    self._failed()
                raise
        if created:
            self._changed()
        return receipt


class ResultClient:
    def __init__(self, address, port, token):
        self.address = lan_address(address)
        self.port = int(port)
        if not 1024 <= self.port <= 65535 or not is_pairing_code(token):
            raise ValueError('Введите порт и шестизначный код DSM.')
        self._token = token

    def _request(self, method, path, body=None):
        connection = HTTPConnection(self.address, self.port, timeout=TIMEOUT * 3)
        try:
            headers = {TOKEN_HEADER: self._token, 'Connection': 'close'}
            if body is not None:
                headers['Content-Type'] = 'application/json'
            connection.request(method, path, body=body, headers=headers)
            response = connection.getresponse()
            length = response.getheader('Content-Length')
            if not length or not length.isdecimal() or int(length) > MAX_RESULT_BYTES:
                raise ValueError('Некорректный ответ Main.')
            data = response.read(MAX_RESULT_BYTES + 1)
            if len(data) != int(length):
                raise ValueError('Неполный ответ Main.')
            if response.status == 403:
                raise ValueError('Main отклонил код записи или не разрешил результаты DSM.')
            if response.status == 429:
                raise ValueError('Слишком много неверных кодов. Повторите через минуту.')
            value = json.loads(data)
            if response.status != 200:
                raise ValueError(value.get('error', 'Main не принял данные.') if isinstance(value, dict) else 'Main не принял данные.')
            if not isinstance(value, dict):
                raise ValueError('Некорректный ответ Main.')
            return value
        except (OSError, HTTPException):
            raise ValueError('Main недоступен. Повторите попытку с тем же результатом.') from None
        finally:
            connection.close()

    def context(self):
        context = self._request('GET', CONTEXT_PATH)
        _identifier(context.get('tournamentId')); _match_id(context.get('matchId'))
        teams = context.get('teams')
        if (not isinstance(teams, list) or len(teams) != 2 or
                not all(isinstance(x, dict) for x in teams) or [x.get('side') for x in teams] != [2, 3]):
            raise ValueError('Некорректные команды Main.')
        if not isinstance(context.get('tournamentName'), str) or len(context['tournamentName']) > 120:
            raise ValueError('Некорректное название турнира Main.')
        for team in teams:
            _identifier(team.get('id'))
            if not isinstance(team.get('name'), str) or len(team['name']) > 120:
                raise ValueError('Некорректное название команды Main.')
        return context

    def submit(self, request):
        validate_request(request)
        receipt = self._request('POST', RESULT_PATH, _encode(request))
        expected = {k: request[k] for k in ('requestId', 'tournamentId', 'left', 'right', 'matchId', 'winner')}
        if receipt != expected:
            raise ValueError('Main вернул неверное подтверждение. Результат сохранён для повтора.')
        return receipt


class PendingResult:
    """One explicitly confirmed unsent or unacknowledged result, durable across restart."""
    def __init__(self, path):
        self.path = Path(path)
        self.request = None
        self.address = self.port = None
        if self.path.exists():
            saved = json.loads(self.path.read_text(encoding='utf-8'))
            self.request = validate_request(saved['request'])
            self.address, self.port = lan_address(saved['address']), int(saved['port'])

    def prepare(self, address, port, context, winner, snapshot):
        if self.request is not None:
            raise ValueError('Сначала отправьте ранее подтверждённый результат.')
        request = build_request(context, winner, snapshot)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        staged = self.path.with_suffix('.tmp')
        with staged.open('wb') as stream:
            stream.write(_encode({'address': lan_address(address), 'port': port, 'request': request}))
            stream.flush()
            os.fsync(stream.fileno())
        staged.replace(self.path)
        self.request, self.address, self.port = request, address, port
        return request

    def acknowledge(self, receipt):
        expected = {k: self.request[k] for k in ('requestId', 'tournamentId', 'left', 'right', 'matchId', 'winner')}
        if receipt != expected:
            raise ValueError('Неверное подтверждение записи результата.')
        self.path.unlink()
        self.request = self.address = self.port = None
