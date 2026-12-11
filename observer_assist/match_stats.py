"""Read-only match statistics for local graphics and opt-in LAN export."""

from functools import partial
from hmac import compare_digest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from ipaddress import IPv4Address, IPv4Interface, IPv4Network
import json
import re
from threading import Event, Thread
from urllib.parse import parse_qs, urlencode, urlsplit

from .json_transport import encode_response, pack_shared_logos, COMPACT_MEDIA
from .broadcast_tables import BROADCAST_ROUTES
from .fight_recap import FIGHT_RECAP_ROUTE
from .hero_stats import HERO_STATS_ROUTE, PLAYER_CARD_ROUTE
from .pov_match_data import POV_MATCH_ROUTE


STATS_ROUTE = '/api/v1/stats'
ALL_STATS_ROUTE = STATS_ROUTE + '/all'
EXPORTS_ROUTE = '/api/v1/exports'
OVERLAYS_ROUTE = '/api/v1/overlays'
MANUAL_JSON_ROUTE = '/api/v1/manual-json'
MANUAL_JSON_ID = re.compile(r'[A-Za-z0-9_-]{1,64}')
MANUAL_JSON_PATH = re.compile(MANUAL_JSON_ROUTE + rf'/({MANUAL_JSON_ID.pattern})')
EXPORT_PROFILE_ID = re.compile(r'[A-Za-z0-9_-]+')
EXPORT_PROFILE_ROUTE = re.compile(EXPORTS_ROUTE + rf'/({EXPORT_PROFILE_ID.pattern})\.(json|csv)')
DATASETS_ROUTE = '/api/v1/datasets'
DATASET_ID = re.compile(r'[0-9a-f]{32}')
DATASET_PATH = re.compile(DATASETS_ROUTE + rf'/({DATASET_ID.pattern})')
STATS_PORT = 53558
LAN_NETWORKS = tuple(map(IPv4Network, ('10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16')))
LAN_HOST_DENIED = 'Use the LAN address copied from the export panel.'
LAN_PEER_DENIED = 'Client is outside the permitted LAN scope.'
LAN_TOKEN_DENIED = 'Missing or invalid access token. Copy the full URL from LAN export.'
ANALYTICS_ROUTE = '/api/v1/tournament-analytics'
TOURNAMENT_SYNC_ROUTE = '/api/v1/tournament-sync'
FINAL_MATCHES_ROUTE = '/api/v1/final-matches'
INTERMEDIATE_MATCHES_ROUTE = '/api/v1/intermediate-matches'


def final_match_cursor(query):
    values = parse_qs(query, keep_blank_values=True).get('after', ['0'])
    if len(values) != 1 or not re.fullmatch(r'[0-9]{1,18}', values[0]):
        raise ValueError('Invalid final match cursor')
    return int(values[0])
STATS_PAGES = ('/stats/', '/hero-stats/', '/player-card/', '/fight-recap/', '/purchases/', '/overview/', '/tournament-analytics/')
STATS_WEB_FILES = {
    '/hud-language-watch.js': ('language-watch.js', 'text/javascript; charset=utf-8'),
    '/hud-overlay-palette.js': ('overlay-palette.js', 'text/javascript; charset=utf-8'),
    '/hud-overlay-palette.css': ('overlay-palette.css', 'text/css; charset=utf-8'),
    '/stats/': ('stats.html', 'text/html; charset=utf-8'),
    '/stats/stats.js': ('stats.js', 'text/javascript; charset=utf-8'),
    '/stats/stats.css': ('stats.css', 'text/css; charset=utf-8'),
    '/hero-stats/': ('hero-stats.html', 'text/html; charset=utf-8'),
    '/hero-stats/hero-stats.js': ('hero-stats.js', 'text/javascript; charset=utf-8'),
    '/hero-stats/hero-stats.css': ('hero-stats.css', 'text/css; charset=utf-8'),
    '/player-card/': ('player-card.html', 'text/html; charset=utf-8'),
    '/player-card/player-card.js': ('player-card.js', 'text/javascript; charset=utf-8'),
    '/player-card/player-card.css': ('player-card.css', 'text/css; charset=utf-8'),
    '/fight-recap/': ('fight-recap.html', 'text/html; charset=utf-8'),
    '/fight-recap/fight-recap.js': ('fight-recap.js', 'text/javascript; charset=utf-8'),
    '/fight-recap/fight-recap.css': ('fight-recap.css', 'text/css; charset=utf-8'),
    '/purchases/': ('purchases.html', 'text/html; charset=utf-8'),
    '/purchases/purchases.js': ('purchases.js', 'text/javascript; charset=utf-8'),
    '/purchases/purchases.css': ('purchases.css', 'text/css; charset=utf-8'),
    '/overview/': ('overview.html', 'text/html; charset=utf-8'),
    '/overview/overview.js': ('overview.js', 'text/javascript; charset=utf-8'),
    '/overview/overview.css': ('overview.css', 'text/css; charset=utf-8'),
    '/tournament-analytics/': ('tournament-analytics.html', 'text/html; charset=utf-8'),
    '/tournament-analytics/tournament-analytics.js': ('tournament-analytics.js', 'text/javascript; charset=utf-8'),
    '/tournament-analytics/tournament-analytics.css': ('tournament-analytics.css', 'text/css; charset=utf-8'),
}


def is_stats_asset(path):
    return (path in STATS_WEB_FILES or path in (
        '/hud-language.json',
        '/hud/packages/deadlock-default/icons.json', '/hud/packages/deadlock-default/icons.webp',
        '/game-icons/catalog.json',
    ) or bool(re.fullmatch(r'/game-icons/icons-[0-9a-f]{16}\.webp', path)))


def is_lan_address(address):
    return any(address in network for network in LAN_NETWORKS)


def lan_client_allowed(interface, peer, *, routed=False):
    """An explicit DSM LAN export can serve token-authenticated private peers.

    Binding still selects one private address. Do not equate that adapter's
    prefix (often /32 for a routed/VPN adapter) with the studio LAN: clients
    on another private subnet can legitimately reach it. Loopback-only binds
    stay this-machine-only and ordinary HUD exports retain their prefix scope.
    """
    if interface.ip.is_loopback:
        return peer.is_loopback and peer in interface.network
    if routed:
        return peer.is_loopback or is_lan_address(peer)
    return peer in interface.network


def validate_profile_id(identifier):
    if not isinstance(identifier, str) or not EXPORT_PROFILE_ID.fullmatch(identifier):
        raise ValueError('Недопустимый ID профиля экспорта.')
    return identifier


def data_value(snapshot, pointer):
    if not pointer.startswith('/'):
        return None
    for part in pointer[1:].split('/'):
        key = part.replace('~1', '/').replace('~0', '~')
        if isinstance(snapshot, dict):
            snapshot = snapshot.get(key)
        elif isinstance(snapshot, list) and re.fullmatch(r'0|[1-9][0-9]{0,8}', key):
            index = int(key)
            snapshot = snapshot[index] if index < len(snapshot) else None
        else:
            return None
    return snapshot


def data_query(snapshot, query):
    fields = parse_qs(query, keep_blank_values=True).get('field')
    if fields is None:
        return snapshot
    return data_value(snapshot, fields[0]) if len(fields) == 1 else None


def match_stats(telemetry, broadcast_url=None):
    data = telemetry or {}
    teams = data.get('teams') or []
    live = any(team.get('players') for team in teams)
    ended = data.get('matchEnded') is True and data.get('terminalUnverified') is not True
    final = ended or data.get('final') is True and data.get('terminalUnverified') is not True
    winner = data.get('winningSide') if type(data.get('winningSide')) is int and data['winningSide'] in (2, 3) else None
    match = broadcast_url.rsplit('/', 1)[-1].partition('_')[0] if broadcast_url else None
    return {
        'version': 1,
        'status': 'live' if live else 'waiting',
        'matchId': match if live or final else None,
        'sampledAt': data.get('sampledAt') if live or final else None,
        'gameClock': data.get('gameClock') if live or final else None,
        **({'firstBlood':data['firstBlood']} if (live or final) and data.get('firstBlood') else {}),
        **({'final': True, 'winningSide': winner} if final else {}),
        **({'matchEnded': True} if ended else {}),
        **({'finalEvidence':data['finalEvidence']} if ended and data.get('finalEvidence')=='native-visible-match-end' else {}),
        **({'matchBinding':data['matchBinding']} if data.get('matchBinding') in ('native-lifecycle-v2','official-match-metadata') else {}),
        **({k:data[k] for k in ('terminalGameClock','terminalSampledAt') if data.get(k) is not None} if ended else {}),
        **({'nativeMatchLive':True,'matchEnded':False} if live and not final and data.get('nativeMatchLive') is True else {}),
        'midBossTimer': data.get('midBossTimer') if live else None,
        'midBossRespawnAt': data.get('midBossRespawnAt') if live else None,
        'midBoss': data.get('midBoss'),
        'teams': teams if live else [],
        'selected': data.get('selected') if live else None,
        'kdaSource': data.get('kdaSource') if live else None,
    }


class StatsLanServer:
    def __init__(self, address, token, snapshot, port=STATS_PORT, *, hero_snapshot=None,
                 fight_snapshot=None, assets=None, stream=None, broadcast=None, all_snapshot=None, pov_snapshot=None,
                 allow_all_trailing_slash=False, players_snapshot=None, player_card_snapshot=None, profile_response=None,
                 analytics_snapshot=None, tournament_snapshot=None, overlay_snapshot=None, manual_response=None,
                 final_match_page=None, intermediate_match_page=None,
                 allow_routed_lan=False, encoded_all_snapshot=None, read_only_local=False, dataset_api=False):
        interface = IPv4Interface(address)
        if read_only_local and (allow_routed_lan or profile_response is not None or manual_response is not None or dataset_api):
            raise ValueError('Неподписанный режим допускает только штатное чтение HUD в выбранной локальной подсети.')
        if not (is_lan_address(interface.ip) or interface.ip.is_loopback) or (not token and not read_only_local):
            raise ValueError('Выберите локальный IPv4-адрес.')
        self.address = str(interface.ip)
        self._token = token
        self._read_only_local=read_only_local
        self._closing = Event()
        routes = {STATS_ROUTE: snapshot}
        if hero_snapshot is not None:
            routes[HERO_STATS_ROUTE] = hero_snapshot
        if fight_snapshot is not None:
            routes[FIGHT_RECAP_ROUTE] = fight_snapshot
        if player_card_snapshot is not None:
            routes[PLAYER_CARD_ROUTE] = player_card_snapshot
        if analytics_snapshot is not None:
            routes[ANALYTICS_ROUTE] = analytics_snapshot
        streams = {path + '/events': read for path, read in routes.items()} if stream else {}
        # Tournament sync is explicit, read-only and never a public asset or SSE stream.
        if tournament_snapshot is not None:
            routes[TOURNAMENT_SYNC_ROUTE] = tournament_snapshot
        if overlay_snapshot is not None:
            routes[OVERLAYS_ROUTE] = overlay_snapshot
        if all_snapshot is not None:
            routes[ALL_STATS_ROUTE] = all_snapshot
        if pov_snapshot is not None:
            routes[POV_MATCH_ROUTE] = pov_snapshot
        if broadcast is not None:
            routes.update({path: partial(broadcast, table) for path, table in BROADCAST_ROUTES.items()})
        if players_snapshot is not None:
            routes['/api/v1/broadcast/players'] = players_snapshot

        class Request(BaseHTTPRequestHandler):
            def setup(request):
                request.request.settimeout(3)
                super().setup()

            def do_GET(request):
                if request.headers.get_all('Host') != [f'{self.address}:{self.port}']:
                    request.send_error(403, LAN_HOST_DENIED)
                    return
                if not lan_client_allowed(interface, IPv4Address(request.client_address[0]), routed=allow_routed_lan):
                    request.send_error(403, LAN_PEER_DENIED)
                    return
                try:
                    address = urlsplit(request.path)
                except ValueError:
                    request.send_error(400)
                    return
                path = address.path
                dataset = DATASET_PATH.fullmatch(path) if dataset_api else None
                if dataset:
                    path = f'{EXPORTS_ROUTE}/dataset-{dataset[1]}.json'
                if allow_all_trailing_slash and path == ALL_STATS_ROUTE + '/':
                    path = ALL_STATS_ROUTE
                read = routes.get(path)
                if path == FINAL_MATCHES_ROUTE and final_match_page is not None:
                    read = partial(final_match_page, address.query)
                if path == INTERMEDIATE_MATCHES_ROUTE and intermediate_match_page is not None:
                    read = partial(intermediate_match_page, address.query)
                events = streams.get(path)
                asset = assets is not None and is_stats_asset(path)
                profile = EXPORT_PROFILE_ROUTE.fullmatch(path) if profile_response is not None else None
                manual = MANUAL_JSON_PATH.fullmatch(path) if manual_response is not None else None
                if read is None and events is None and profile is None and manual is None and not asset:
                    request.send_error(404)
                    return
                # Stat's bare LAN URL also reads the POV section (atomic or
                # legacy endpoint), so a missing key remains valid for the
                # read-only subnet. Previously copied signed POV links
                # remain valid; verify the persisted key when supplied.
                query = parse_qs(address.query, keep_blank_values=True)
                signed_pov = read_only_local and path == POV_MATCH_ROUTE and self._token and 'token' in query
                if signed_pov or not read_only_local and (read is not None or events is not None or profile is not None or manual is not None or path in STATS_PAGES):
                    keys = query.get('token', [])
                    if len(keys) != 1 or not keys[0].isascii() or not compare_digest(keys[0], self._token):
                        request.send_error(403, LAN_TOKEN_DENIED)
                        return
                if events is not None:
                    stream(request, events, stopped=self._closing.is_set)
                    return
                if path == ALL_STATS_ROUTE and encoded_all_snapshot is not None and 'field' not in parse_qs(address.query, keep_blank_values=True):
                    body = encoded_all_snapshot()
                    kind = 'application/json; charset=utf-8'
                elif read is not None:
                    try:
                        value = read()
                    except ValueError:
                        request.send_error(400)
                        return
                    if path == ALL_STATS_ROUTE:
                        value = data_query(value, address.query)
                    if path in (ALL_STATS_ROUTE, OVERLAYS_ROUTE) and COMPACT_MEDIA in request.headers.get('Accept','') and 'field' not in parse_qs(address.query, keep_blank_values=True):
                        value = pack_shared_logos(value)
                    body = json.dumps(value, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
                    kind = 'application/json; charset=utf-8'
                elif manual is not None:
                    body = manual_response(manual.group(1))
                    if body is None:
                        request.send_error(404)
                        return
                    kind = 'application/json; charset=utf-8'
                elif profile is not None:
                    result = profile_response(*profile.groups())
                    if result is None:
                        request.send_error(404)
                        return
                    body, kind = result
                else:
                    try:
                        result = assets(path)
                    except OSError:
                        result = None
                    if result is None:
                        request.send_error(404)
                        return
                    body, kind = result
                body, encoding = encode_response(body, kind, request.headers.get('Accept-Encoding'))
                request.send_response(200)
                request.send_header('Content-Type', kind)
                if kind.startswith('application/json'):
                    request.send_header('Vary', 'Accept, Accept-Encoding')
                if encoding:
                    request.send_header('Content-Encoding', encoding)
                if read is not None or profile is not None or manual is not None:
                    request.send_header('Access-Control-Allow-Origin', '*')
                request.send_header('Cache-Control', 'no-store')
                request.send_header('X-Content-Type-Options', 'nosniff')
                request.send_header('Referrer-Policy', 'no-referrer')
                request.send_header('Content-Length', str(len(body)))
                request.end_headers()
                try:
                    request.wfile.write(body)
                except OSError:
                    pass

            def log_message(request, *args):
                pass

        self._server = ThreadingHTTPServer((self.address, port), Request)
        self.port = self._server.server_port
        Thread(target=self._server.serve_forever, kwargs={'poll_interval': 0.1}, daemon=True).start()

    @property
    def url(self):
        return self._url(STATS_ROUTE)

    @property
    def hero_url(self):
        return self._url(HERO_STATS_ROUTE)

    @property
    def pov_url(self):
        # Same read-only subnet policy as the Stat URL; signed-mode
        # servers retain their original token-authenticated links.
        return self._url(POV_MATCH_ROUTE)

    def data_url(self, pointer=None):
        query = {'field': pointer} if pointer is not None else {}
        return self._url(ALL_STATS_ROUTE, **query)

    def graphic_url(self, path):
        if path not in STATS_PAGES:
            raise ValueError('Неизвестная таблица статистики.')
        return self._url(path)

    def broadcast_url(self, path):
        if path not in BROADCAST_ROUTES:
            raise ValueError('Неизвестная таблица для графики.')
        return self._url(path)

    def profile_url(self, identifier, file_format='json'):
        identifier = validate_profile_id(identifier)
        if file_format not in ('json', 'csv'):
            raise ValueError('Неизвестный формат экспорта.')
        return self._url(f'{EXPORTS_ROUTE}/{identifier}.{file_format}')

    def manual_url(self, identifier):
        if not isinstance(identifier, str) or not MANUAL_JSON_ID.fullmatch(identifier):
            raise ValueError('Недопустимый идентификатор JSON.')
        return self._url(f'{MANUAL_JSON_ROUTE}/{identifier}')

    def dataset_url(self, identifier):
        if not isinstance(identifier, str) or not DATASET_ID.fullmatch(identifier):
            raise ValueError('Недопустимый идентификатор набора данных.')
        return self._url(f'{DATASETS_ROUTE}/{identifier}')

    def _url(self, path, **query):
        params={**({} if self._read_only_local else {'token':self._token}),**query}
        return f'http://{self.address}:{self.port}{path}' + ('?'+urlencode(params) if params else '')

    def close(self):
        self._closing.set()
        self._server.shutdown()
        self._server.server_close()
