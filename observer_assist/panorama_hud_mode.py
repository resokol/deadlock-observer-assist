"""Serve local HUD web packages and their current Panorama state."""

from base64 import b64encode
from copy import deepcopy
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from ipaddress import ip_address
import json
from mimetypes import guess_type
from pathlib import Path, PurePosixPath
import re
import sys
from sqlite3 import Error as SqliteError
from threading import Condition, Thread
from time import monotonic, time_ns
from urllib.parse import parse_qs, unquote, urlsplit

from .json_transport import encode_response
from .broadcast_tables import BROADCAST_ROUTES, broadcast_rows
from .fight_recap import FIGHT_RECAP_ROUTE, FightRecap, example_recap
from .final_winner import FinalWinnerLookup, NATIVE_FINAL_EVIDENCE
from .hud_nicknames import clean_aliases, with_display_names, with_tournament_display_names
from .hud_match_backup import merge_tournament_observation
from .hud_packages import WEB_ROOT, is_battle_report_id
from .hud_web_language import STOCK_PACKAGES, localize
from .game_icons import icon_root, refresh
from .hero_stats import HERO_STATS_ROUTE, PLAYER_CARD_FIELDS, PLAYER_CARD_ROUTE, HeroStatistics, public_telemetry, _match_metadata
from .match_analytics import player_rates, win_estimate
from .match_stats import ANALYTICS_ROUTE, ALL_STATS_ROUTE, OVERLAYS_ROUTE, FINAL_MATCHES_ROUTE, INTERMEDIATE_MATCHES_ROUTE, final_match_cursor, STATS_ROUTE, STATS_WEB_FILES, data_query, is_stats_asset, match_stats
from .minimap_graphics import SpectatorMinimap, minimap_preview, minimap_editor_preview
from .observer_fade import DEFAULT_FADE_MS, valid_fade_ms
from .pov_match_data import POV_MATCH_ROUTE, make_pov_snapshot
from .tournament_analytics import (tournament_analytics as build_tournament_analytics,
                                   CAROUSEL_DEFAULT_SECONDS, valid_carousel_seconds)


PORT = 53557
STATS_READERS = {STATS_ROUTE: 'stats', HERO_STATS_ROUTE: 'hero_stats', FIGHT_RECAP_ROUTE: 'fight_recap', PLAYER_CARD_ROUTE: 'player_card', ANALYTICS_ROUTE: 'tournament_analytics'}
WEB_FILES = {
    '/hud/': ('active.html', 'text/html; charset=utf-8'),
    '/hud-layout.js': ('layout.js', 'text/javascript; charset=utf-8'),
    '/hud-active.js': ('active.js', 'text/javascript; charset=utf-8'),
    '/hud/graphics/': ('observer-graphics.html', 'text/html; charset=utf-8'),
    '/hud-observer-fade.js': ('observer-fade.js', 'text/javascript; charset=utf-8'),
    '/hud-observer-graphics.js': ('observer-graphics.js', 'text/javascript; charset=utf-8'),
    '/hud-client.js': ('client.js', 'text/javascript; charset=utf-8'),
    '/hud-player-status.css': ('player-status.css', 'text/css; charset=utf-8'),
    '/hud-rift.js': ('rift.js', 'text/javascript; charset=utf-8'),
    '/hud-rift.css': ('rift.css', 'text/css; charset=utf-8'),
    '/hud-mid-boss.js': ('mid-boss.js', 'text/javascript; charset=utf-8'),
    '/hud-match-extras.js': ('match-extras.js', 'text/javascript; charset=utf-8'),
    '/hud-match-extras.css': ('match-extras.css', 'text/css; charset=utf-8'),
    '/hud-player-effects.js': ('player-effects.js', 'text/javascript; charset=utf-8'),
    '/hud-streak-ring.svg': ('streak-ring.svg', 'image/svg+xml'),
    '/hud-match-clock.js': ('match-clock.js', 'text/javascript; charset=utf-8'),
    '/hud-inventory.js': ('inventory.js', 'text/javascript; charset=utf-8'),
    '/hud-editor/': ('editor/index.html', 'text/html; charset=utf-8'),
    '/hud-editor/editor.css': ('editor/editor.css', 'text/css; charset=utf-8'),
    '/hud-editor/editor.js': ('editor/editor.js', 'text/javascript; charset=utf-8'),
    '/hud-editor/canvas.css': ('editor/canvas.css', 'text/css; charset=utf-8'),
    '/hud-editor/render.js': ('editor/render.js', 'text/javascript; charset=utf-8'),
    '/hud-editor/overlay.html': ('editor/overlay.html', 'text/html; charset=utf-8'),
    '/hud-editor/overlay.js': ('editor/overlay.js', 'text/javascript; charset=utf-8'),
    '/hud-editor/hud_code.js': ('editor/hud_code.js', 'text/javascript; charset=utf-8'),
    **STATS_WEB_FILES,
}
WEB_TYPES = {
    '.html': 'text/html',
    '.css': 'text/css',
    '.js': 'text/javascript',
    '.mjs': 'text/javascript',
    '.json': 'application/json',
    '.svg': 'image/svg+xml',
    '.webp': 'image/webp',
}
WEB_POLICY = (
    "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data: blob:; font-src 'self' data:; media-src 'self' blob:; "
    "object-src 'none'; form-action 'none'; base-uri 'self'; frame-ancestors 'self'"
)
STUDIO_POLICY = (WEB_POLICY
                 .replace("img-src 'self' data: blob:", "img-src 'self' data: blob: http: https:")
                 .replace("media-src 'self' blob:", "media-src 'self' blob: http: https:")
                 + "; frame-src 'self' http: https:")
VIDEO_FORMATS = ('video', 'mjpeg', 'iframe')
_FOLLOW_RAW_TELEMETRY = object()


def _with_patron_names(telemetry):
    # The relay can supply exact HP without Panorama's localized name.
    # Valve npc_units.vdata maps Amber to King and Sapphire to Mother.
    # Use the actual game side, never the tournament's team or palette.
    health = telemetry.get('patronHealth') or {}
    patrons = {str(r['side']) for r in telemetry.get('objectiveBars') or ()
               if r.get('kind') == 'patron' and r.get('side') in (2, 3)}
    if not health and not patrons:
        return telemetry
    names = {'2': 'king', '3': 'archmother'}
    for side, other in (('2', '3'), ('3', '2')):
        observed = (health.get(side) or {}).get('patron')
        if observed in ('king', 'archmother'):
            names = {side: observed, other: 'king' if observed == 'archmother' else 'archmother'}
            break
    for side, name in names.items():
        reading = health.get(side) or {}
        if ((reading or side in patrons) and not reading.get('unavailable')
                and reading.get('patron') not in ('king', 'archmother')):
            health = {**health, side: {**reading, 'patron': name}}
    if health is telemetry.get('patronHealth') or not health:
        return telemetry
    return {**telemetry, 'patronHealth': health}


def _player_status(snapshot):
    if not snapshot or not isinstance(snapshot.get('selected'), dict):
        return snapshot
    selected = snapshot['selected']
    hp, maximum = selected.get('hp'), selected.get('maxHp')
    if not selected.get('player') or type(hp) is not int or type(maximum) is not int or maximum <= 0:
        return snapshot
    updated = dict(selected)
    if type(updated.get('lowHp')) is not bool:
        updated['lowHp'] = 0 < hp and hp * 4 <= maximum
    streak = selected.get('killStreak')
    if type(streak) is int and streak >= 0 and type(updated.get('killingSpree')) is not bool:
        updated['killingSpree'] = streak >= 3
    return {**snapshot, 'selected': updated}


def video_origin(url):
    if not isinstance(url, str) or not url or len(url) > 2048:
        return None
    if any(ord(char) < 33 or char in "\\<>'\"" for char in url):
        return None
    try:
        parsed = urlsplit(url)
        host = parsed.hostname
        port = parsed.port
        if parsed.scheme not in ('http', 'https') or not host or parsed.username is not None or port == 0:
            return None
        try:
            address = ip_address(host)
        except ValueError:
            host = host.encode('idna').decode('ascii')
            if not re.fullmatch(r'[a-z0-9](?:[a-z0-9.-]*[a-z0-9.])?', host):
                return None
        else:
            if getattr(address, 'scope_id', None):
                return None
            host = f'[{address}]' if address.version == 6 else str(address)
    except (ValueError, UnicodeError):
        return None
    suffix = f':{port}' if port and port != (443 if parsed.scheme == 'https' else 80) else ''
    return f'{parsed.scheme}://{host}{suffix}'


class PanoramaTelemetryServer:
    def __init__(self, port=PORT, packages=None, game_icons=None, minimap=None, *, match_backup=None, tournament_provider=None, winner_metadata=None):
        self._match_backup = match_backup
        self._final_winner = FinalWinnerLookup(winner_metadata or _match_metadata, self._save_final_winner,
                                              on_completed_metadata=self._save_completed_metadata,
                                              on_counters=self._save_final_counters) if match_backup is not None else None
        self._tournament_provider = tournament_provider
        self._analytics = build_tournament_analytics(None)
        self._dsm_overlay_data = None
        self._carousel_seconds = CAROUSEL_DEFAULT_SECONDS
        # A Browser source can remain loaded in OBS across manager upgrades.
        # Its existing JS must detect changed shipped graphics instead of
        # reconnecting forever with an old compositor. Keep this content
        # revision independent from live telemetry and operator preferences.
        graphic_names = ('observer-', 'overlay-palette.', 'overview.', 'stats.',
                         'hero-stats.', 'fight-recap.', 'player-card.',
                         'tournament-analytics.', 'purchases.', 'match-extras.', 'streak-ring.', 'player-effects.')
        digest = sha256()
        for path in sorted(WEB_ROOT.iterdir()):
            if path.is_file() and path.name.startswith(graphic_names):
                digest.update(path.name.encode('utf-8') + b'\0' + path.read_bytes() + b'\0')
        self._observer_revision = digest.hexdigest()[:16]
        self._observer_fade_ms = DEFAULT_FADE_MS
        self._observer_route = None
        self._observer_mode = 'summary'
        self.language = 'ru'
        self.explicit_team_names = set()
        self._updates = Condition()
        self._telemetry = None
        self._hud_telemetry = None
        self.objective_status = {'reason': 'no-source'}
        self._player_aliases = {}
        self._directory_names = {}
        self._nickname_scale_draft = None
        self._player_card_fields = tuple(PLAYER_CARD_FIELDS)
        self._hero_source = None
        self._pov_source = None
        self._pov_match_id = None
        self._hero_statistics = HeroStatistics()
        self._tournament_history = None
        self._series_history = None
        self._overlay_checkpoints = {}
        self._tournament_match = None
        self._last_tournament_observation = None
        self._prediction = None
        self._prediction_at = float('-inf')
        self._purchase_visibility = {}
        self._fight_recap = FightRecap()
        self._fight_match = None
        self._broadcast_url = None
        self._pov = '', 'video'
        self._series = None
        self._revision = 0
        self._closing = False
        self.packages = packages
        self._native_minimap_colors = True
        self._minimap_state = None
        self._minimap_status_seen = False
        self._minimap_warm_key = None
        self._minimap_warm_at = 0.0
        self._minimap = minimap
        if self._minimap is None and packages and sys.platform == 'win32':
            self._minimap = SpectatorMinimap()
        self._game_icons = Path(game_icons) if game_icons is not None else icon_root()
        self._preview = json.loads((WEB_ROOT / 'preview.json').read_text(encoding='utf-8')) if packages else None
        self._recap_preview = example_recap(self._preview)

        class Request(BaseHTTPRequestHandler):
            def do_GET(request):
                if request.headers.get('Host') not in (
                    f'127.0.0.1:{self.port}', f'localhost:{self.port}',
                ):
                    request.send_error(403)
                    return
                try:
                    path = urlsplit(request.path)
                    stats_reader = STATS_READERS.get(path.path.removesuffix('/events')) if path.path.endswith('/events') else None
                    if stats_reader:
                        preview = parse_qs(path.query).get('preview') == ['1']
                        read = getattr(self, stats_reader)
                        self.events(request, lambda: read(preview))
                        return
                    if path.path == '/api/v1/observer-graphics/events':
                        self.events(request, self.observer_graphics_state, minimum_interval=0.15)
                        return
                    if path.path == '/hud-editor/events' and self.packages:
                        preview = parse_qs(path.query).get('preview') == ['1']
                        self.events(request, lambda: {
                            'telemetry': self._graphics_telemetry(preview), **self._pov_state(),
                            **({'series': self._series} if self._series is not None else {}),
                        })
                        return
                    if path.path.startswith('/api/v1/huds/') and path.path.endswith('/events'):
                        package_id = path.path.removeprefix('/api/v1/huds/').removesuffix('/events')
                        preview = parse_qs(path.query).get('preview') == ['1']
                        self.events(request, lambda: self._state(package_id, preview), named_heartbeat=True)
                        return
                    result = self._route(path)
                except (OSError, ValueError, SqliteError):
                    request.send_error(404)
                    return
                if result is None:
                    request.send_error(404)
                    return
                body, kind = result
                body, encoding = encode_response(body, kind, request.headers.get('Accept-Encoding'))
                request.send_response(200)
                request.send_header('Content-Type', kind)
                if kind.startswith('application/json'):
                    request.send_header('Vary', 'Accept-Encoding')
                if encoding:
                    request.send_header('Content-Encoding', encoding)
                request.send_header('Cache-Control', 'no-store')
                request.send_header('X-Content-Type-Options', 'nosniff')
                request.send_header('Cross-Origin-Resource-Policy', 'same-origin')
                request.send_header('Content-Security-Policy', self._web_policy(path.path))
                request.send_header('Content-Length', str(len(body)))
                request.end_headers()
                try:
                    request.wfile.write(body)
                except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                    pass

            def log_message(request, *args):
                pass

        self._server = ThreadingHTTPServer(('127.0.0.1', port), Request)
        self.port = self._server.server_port
        Thread(target=self._server.serve_forever, kwargs={'poll_interval': 0.1}, daemon=True).start()
        if self._final_winner is not None and hasattr(match_backup, 'pending_game_winners'):
            try:
                legacy = match_backup.pending_legacy_metadata() if hasattr(match_backup, 'pending_legacy_metadata') else []
                pending_winners = match_backup.pending_game_winners()
                if hasattr(match_backup, 'pending_game_awards'):
                    pending_winners = [*pending_winners, *match_backup.pending_game_awards()]
            except (OSError, ValueError, SqliteError):
                legacy, pending_winners = [], []
            legacy_ids = {ident for ident, _ in legacy}
            for ident, pending in legacy:
                self._final_winner.observe(ident, pending, reconcile=True)
            for ident, pending in pending_winners:
                if ident not in legacy_ids:
                    self._final_winner.observe(ident, pending)
        if packages and port and game_icons is None and sys.platform == 'win32':
            from .steam import find_deadlock_citadel

            try:
                refresh(find_deadlock_citadel())
            except (OSError, RuntimeError):
                pass

    @property
    def url(self):
        return f'http://127.0.0.1:{self.port}'

    @property
    def telemetry(self):
        return self._telemetry

    @telemetry.setter
    def telemetry(self, value):
        self.publish(value)

    def _set_pov(self, value, match_id):
        self._pov_match_id = match_id
        self._pov_source = (value if isinstance(value,dict) and match_id
                            and str(value.get('matchId'))==str(match_id) else None)

    def publish_pov(self, value, match_id):
        """Publish the position-only feed before any statistics processing."""
        with self._updates:
            self._set_pov(value,match_id)

    def publish(self, value, broadcast_url=None, *, hud_value=_FOLLOW_RAW_TELEMETRY, match_id=None, pov_value=None, native_value=None):
        value = _player_status(value)
        if value and value.get('firstBloodMatchId') and str(match_id or (broadcast_url or '').rsplit('/',1)[-1].partition('_')[0]) != value['firstBloodMatchId']:
            value = {k:v for k,v in value.items() if k not in ('firstBlood','firstBloodMatchId')}
        public = public_telemetry(value)
        graphic = public if hud_value is _FOLLOW_RAW_TELEMETRY else public_telemetry(_player_status(hud_value))
        if match_id is None and broadcast_url:
            match_id = broadcast_url.rsplit('/', 1)[-1].partition('_')[0]
        with self._updates:
            # Optional native roster is scoped to the exact same match and
            # never mixed into stats/graphics or saved as a final.
            self._native_panorama = deepcopy(native_value)
            self._set_pov(pov_value,match_id)
            changed_match_data = value != self._hero_source or match_id != self._fight_match
            now = monotonic()
            previous_prediction = self._prediction
            if match_id != self._fight_match or not graphic:
                self._prediction = None
                self._prediction_at = float('-inf')
            if graphic and now - self._prediction_at >= 1:
                self._prediction = win_estimate(graphic)
                self._prediction_at = now
            if (value != self._hero_source or graphic != self._hud_telemetry or self._prediction != previous_prediction or
                    broadcast_url != self._broadcast_url or match_id != self._fight_match):
                if value != self._hero_source or match_id != self._fight_match:
                    self._fight_recap.observe(value, match_id)
                if match_id != self._fight_match:
                    self._tournament_match = None
                    if match_id:
                        previous = self._last_tournament_observation
                        if previous and previous.get('matchId') == str(match_id):
                            self._tournament_match = previous
                        elif self._match_backup is not None:
                            # One bounded local read per identified match change,
                            # not on each telemetry or rendering update.
                            try:
                                self._tournament_match = self._match_backup.recover_observation(match_id)
                            except (OSError, ValueError, SqliteError):
                                pass  # current telemetry remains usable
                if match_id and value:
                    # Preserve raw game fields (including a rosterless native
                    # end clock), with the version/status envelope from match_stats.
                    observation = {**match_stats(value, broadcast_url), **value}
                    if not value.get('matchId'):
                        observation['matchId'] = str(match_id)
                    self._tournament_match = merge_tournament_observation(self._tournament_match, observation, match_id)
                    if self._tournament_match is not None:
                        self._last_tournament_observation = self._tournament_match
                        prior=self._overlay_checkpoints.get(str(match_id))
                        if prior and self._tournament_match.get('matchEnded') is True and (not prior.get('matchEnded') or prior.get('teams')!=self._tournament_match.get('teams')):
                            self._overlay_checkpoints[str(match_id)]={**self._tournament_match,'overlayCheckpoint':prior['overlayCheckpoint']}
                            self._refresh_overlay_history()
                self._fight_match = match_id
                self._hero_source = value
                self._telemetry = public
                self._hud_telemetry = graphic
                self._broadcast_url = broadcast_url
                self._revision += 1
                self._updates.notify_all()
        if changed_match_data and self._match_backup is not None:
            self._match_backup.observe(value, match_id)
            self._final_winner.observe(match_id, value)

    def archive_match_final(self, snapshot):
        """Archive a terminal event independently of the current spectator HUD."""
        if self._match_backup is None or not isinstance(snapshot,dict):
            return False
        ident=snapshot.get('matchId')
        if (not ident or snapshot.get('matchEnded') is not True or
                snapshot.get('finalEvidence')!=NATIVE_FINAL_EVIDENCE):
            return False
        saved=self._match_backup.observe(snapshot,ident)
        with self._updates:
            prior=self._overlay_checkpoints.get(str(ident))
            if prior:
                base=self._tournament_match if self._fight_match==str(ident) else prior
                final=merge_tournament_observation(base or prior,snapshot,ident)
                if final and final.get('matchEnded') and (not prior.get('matchEnded') or prior.get('teams')!=final.get('teams')):
                    self._overlay_checkpoints[str(ident)]={**final,'overlayCheckpoint':prior['overlayCheckpoint']}
                    self._refresh_overlay_history()
                    self._revision+=1
                    self._updates.notify_all()
        self._final_winner.observe(ident,snapshot)
        return saved

    def _save_final_winner(self, match_id, side):
        # A delayed result belongs only to the durable archive of its own
        # match. It must never put a new live match in a terminal state.
        self._match_backup.flush()
        record = self._match_backup.game_final_record(match_id)
        if not record or not record.get('records'):
            return  # retraction or missing native evidence: never create a final
        prior = record['records'][0]['snapshot']
        if prior.get('winningSide') is not None or prior.get('finalEvidence') != NATIVE_FINAL_EVIDENCE:
            return
        binding = prior.get('matchBinding')
        self._match_backup.observe({'matchId': match_id, 'matchEnded': True,
                                    'finalEvidence': NATIVE_FINAL_EVIDENCE,
                                    **({'matchBinding': binding} if binding else {}),
                                    'winningSide': side}, match_id)

    def _save_final_counters(self, match_id, document):
        from stat_manager.final_queue import official_final
        from .hud_match_backup import verified_counters
        from .final_winner import delayed_counters, needs_award
        self._match_backup.flush()
        record=self._match_backup.game_final_record(match_id)
        if not record or not record.get('records'):
            return
        prior=record['records'][0]['snapshot']
        official=official_final(document,match_id) if delayed_counters(prior) else None
        awards_only=official is None
        if awards_only and needs_award(prior):
            official=official_final(document,match_id,awards_only=True)
        if official:
            updated=verified_counters(prior,official,awards_only=awards_only)
            if updated:
                self._match_backup.observe(updated,match_id)
                prior = updated
        # A published winner without a trophy is common while metadata is
        # still being filled. Keep the calculated result until Rank1 arrives.
        return not needs_award(prior) and not delayed_counters(prior)

    def _save_completed_metadata(self, match_id, duration, side):
        # Reconcile only an already persisted legacy native result. The store
        # rechecks source authority and match binding at the moment of commit.
        self._match_backup.apply_completed_metadata(match_id, duration, side)

    def set_pov_source(self, url, media_format):
        if not isinstance(url, str) or media_format not in VIDEO_FORMATS or (url and not video_origin(url)):
            raise ValueError('Недопустимый источник видео POV.')
        with self._updates:
            source = url, media_format
            if source != self._pov:
                self._pov = source
                self._revision += 1
                self._updates.notify_all()

    def set_directory_names(self, players):
        # Resolve account IDs privately. Only the broadcast label reaches the HUD.
        names = {p['accountId']: p['nickname'] for p in players
                 if p.get('accountId') and p.get('nickname') and not p.get('archived')}
        with self._updates:
            if names != self._directory_names:
                self._directory_names = names
                self._revision += 1
                self._updates.notify_all()

    def set_player_aliases(self, aliases):
        aliases = clean_aliases(aliases)
        with self._updates:
            if aliases != self._player_aliases:
                self._player_aliases = aliases
                self._revision += 1
                self._updates.notify_all()

    def set_player_card_fields(self, fields):
        selected = tuple(key for key in PLAYER_CARD_FIELDS if key in fields)
        with self._updates:
            if selected != self._player_card_fields:
                self._player_card_fields = selected
                self._revision += 1
                self._updates.notify_all()

    def set_series(self, best_of, left_wins, right_wins):
        if (any(type(value) is not int for value in (best_of, left_wins, right_wins)) or
                not 1 <= best_of <= 9 or not 0 <= left_wins <= best_of // 2 + 1 or
                not 0 <= right_wins <= best_of // 2 + 1 or left_wins + right_wins > best_of):
            raise ValueError('Проверьте формат и счёт серии.')
        series = {'bestOf': best_of, 'leftWins': left_wins, 'rightWins': right_wins}
        with self._updates:
            if series != self._series:
                self._series = series
                self._revision += 1
                self._updates.notify_all()

    def hud_live_available(self):
        """Native HUD data, not a manual SourceTV statistics-only stream."""
        with self._updates:
            frame = self._hud_telemetry
            return bool(frame and any(team.get('players') for team in frame.get('teams', [])))

    def _graphics_telemetry(self, preview, *, live_text=False):
        telemetry = (with_display_names(self._preview, self._player_aliases) if preview else
                     with_tournament_display_names(self._hud_telemetry, self._player_aliases,
                                                   self._tournament_history, self._hero_source,
                                                   directory=self._directory_names,
                                                   nickname_draft=self._nickname_scale_draft if live_text else None))
        if telemetry is None:
            return None
        if not preview and self._fight_match:
            telemetry = {**telemetry, 'matchId': str(self._fight_match)}
        telemetry = _with_patron_names(telemetry)
        forecast = win_estimate(telemetry) if preview else self._prediction
        return {**telemetry, 'winEstimate': forecast} if forecast is not None else telemetry

    def _pov_state(self):
        url, media_format = self._pov
        return {'povUrl': url, 'povFormat': media_format} if url else {}

    def _web_policy(self, path):
        if path in ('/hud-editor/', '/hud-editor/overlay.html'):
            return STUDIO_POLICY
        if path.startswith('/hud/packages/') and self.packages:
            package_id, _, asset = path.removeprefix('/hud/packages/').partition('/')
            if asset in ('', 'index.html'):
                package = self.packages.get(package_id)
                if package and 'studio.json' in package.files:
                    return STUDIO_POLICY
        return WEB_POLICY

    def set_tournament_history(self, history):
        from .tournaments import series_final_history
        with self._updates:
            self._tournament_history = history
            data=getattr(history,'data',None)
            self._series_history = series_final_history(history, self._match_backup, self._last_tournament_observation)
            checkpoints=self._match_backup.overlay_checkpoints(data['id']) if self._match_backup is not None and data else []
            self._overlay_checkpoints={str(s['matchId']):s for s in checkpoints}
            self._refresh_overlay_history()
            self._revision += 1
            self._updates.notify_all()
        if self._match_backup is not None:
            data = getattr(history, 'data', None) or {}
            self._match_backup.confirm_results({match['id']: match['winner'] for match in data.get('matches', [])})

    def set_dsm_overlay_history(self, data):
        """Opt-in read-only qualification snapshot; does not alter HUD Gold."""
        with self._updates:
            self._dsm_overlay_data = deepcopy(data)
            self._refresh_overlay_history()
            self._revision += 1
            self._updates.notify_all()

    def _refresh_overlay_history(self):
        from .tournaments import checkpoint_history
        from .dsm_overlay_history import reporting_history
        projected=reporting_history(self._dsm_overlay_data,self._tournament_history)
        if projected is None:
            projected=checkpoint_history(self._series_history,self._overlay_checkpoints.values())
        self._analytics=build_tournament_analytics(getattr(projected,'data',None))
        self._hero_statistics.set_tournament_history(projected)

    def tournament_match(self):
        with self._updates:
            return deepcopy(self._tournament_match)

    @staticmethod
    def _rates(stats):
        return {**stats, 'teams': [{**team, 'players': [{**p, **{k: v for k, v in player_rates(p, stats['gameClock']).items() if v is not None}}
                                                     for p in (team.get('players') or [])]} for team in stats['teams']]}

    def _named_stats(self, source):
        if self._player_aliases or self._tournament_history is not None or self._directory_names:
            source = with_tournament_display_names(source, self._player_aliases,
                                                   self._tournament_history, self._hero_source,
                                                   directory=self._directory_names)
        stats = self._rates(match_stats(source, self._broadcast_url))
        if self._prediction is not None:
            stats['winEstimate'] = self._prediction
        if (stats['status'] == 'live' or stats.get('final') is True) and self._fight_match:
            stats['matchId'] = str(self._fight_match)
        if self._tournament_history is not None and self._tournament_history.name:
            stats['tournamentName'] = self._tournament_history.name
            stats['teams'] = [{**t, **({'name': n} if (n := self._tournament_history.team_name(t['side'])) else {})}
                              for t in stats['teams']]
        return stats

    def _overlay_context(self, preview=False):
        if self.packages is None:
            return {}
        active = self.packages.active() or {}
        settings = self._display_settings(active.get('id')) or {}
        colors, names, logos = {}, {}, {}
        for side, key, default_color, default_name in ((2, 'left', '#efad45', 'Янтарные'),
                                                        (3, 'right', '#94b8ff', 'Сапфировые')):
            color = settings.get(key + 'Color')
            colors[key] = color if isinstance(color, str) and re.fullmatch(r'#[0-9a-fA-F]{6}', color) else default_color
            name = self._tournament_history.team_name(side) if not preview and self._tournament_history else None
            fallback = ('Amber' if side == 2 else 'Sapphire') if self.language == 'en' else default_name
            names[str(side)] = name or settings.get(key + 'Name') or fallback
            if not preview and self._tournament_history is not None:
                logo = self._tournament_history.team_logo(side)
                if logo:
                    logos[str(side)] = logo
        return {'teamColors': colors, 'teamNames': names, **({'teamLogos': logos} if logos else {}),
                'hudPackage': active.get('id'), 'hudVariant': active.get('variant', '')}

    def _purchase_setting(self, package_id, settings):
        saved = settings.get('showPurchaseHistory') is True
        override = self._purchase_visibility.get(package_id)
        if override is None:
            # Alt+5 is always closed when a new broadcast session starts.
            self._purchase_visibility[package_id] = (saved, False)
            return False
        if override[0] == saved:
            return override[1]
        # Explicit changes from the settings page are honoured immediately.
        self._purchase_visibility[package_id] = (saved, saved)
        return saved

    def toggle_purchase_history(self):
        with self._updates:
            active = self.packages.active() if self.packages else None
            package_id = active.get('id') if active else None
            settings = self.packages.settings(package_id) if package_id else None
            if settings is None or 'showPurchaseHistory' not in settings:
                raise ValueError('Активный HUD не содержит встроенной истории покупок.')
            visible = not self._purchase_setting(package_id, settings)
            self._purchase_visibility[package_id] = (settings['showPurchaseHistory'] is True, visible)
            self._revision += 1
            self._updates.notify_all()
            return visible

    def stats(self, preview=False):
        with self._updates:
            stats = self._rates(match_stats(self._preview)) if preview else self._named_stats(self._telemetry)
            return {**stats, **self._overlay_context(preview)}

    def hero_stats(self, preview=False):
        with self._updates:
            stats = match_stats(self._preview) if preview else self._named_stats(self._hero_source)
            context = self._overlay_context(preview)
            history = self._tournament_history
            teams = self._analytics.get('teams', []) if history and not preview else []
            rates = {}
            for side in (2, 3):
                if not teams:
                    break
                # DSM can use different IDs. Only accept a unique registered name.
                ident = history.left if side == 2 else history.right
                name = history.team_name(side)
                rows = [t for t in teams if t['id'] == ident] if ident else []
                if not rows and name:
                    rows = [t for t in teams if t['name'].strip().casefold() == name.strip().casefold()]
                if len(rows) == 1 and rows[0].get('matches'):
                    rates[side] = rows[0]['winRate']
        result = self._hero_statistics.state(stats, preview)
        for team in result.get('teams', []):
            if team['side'] in rates:
                team['winRate'] = rates[team['side']]
        return {**result, **context}

    def player_card(self, preview=False):
        with self._updates:
            source = self._preview if preview else self._hero_source
            stats = (match_stats(with_display_names(source, self._player_aliases)) if preview else
                     self._named_stats(with_display_names(source, self._player_aliases)))
            fields = self._player_card_fields
        context = self._overlay_context(preview)
        settings = self._display_settings(context.get('hudPackage')) or {}
        selected = stats.get('selected') or {}
        members = [p for t in stats.get('teams', []) for p in t.get('players', [])
                   if selected.get('player') and selected['player'] == p.get('name')]
        member = members[0] if len(members)==1 else {}
        active = bool(selected.get('player') and not (source or {}).get('matchEnded') and
                      not (source or {}).get('cameraSwitching') and not (source or {}).get('frameHeld'))
        paper = context.get('hudPackage') == 'battle-report-stock-8703'
        effects_dock = not paper or 'showProtection' in settings
        shields = effects_dock and settings.get('showProtection') is not False and any(
            isinstance(item,dict) and (value := item.get('text')) is not None and
            bool(str(value).strip()) and not re.fullmatch(r'0(?:\.0+)?', str(value).strip())
            for key in ('bulletShield','techShield') for item in selected.get(key) or [])
        buffs = not paper and any(isinstance(b,dict) and b.get('kind') in ('gun','casting','movement','survival') and
                    type(b.get('secondsRemaining')) in (int,float) and b['secondsRemaining'] > 0
                    for b in member.get('bridgeBuffs') or [])
        health_visible = settings.get('showHealth') is not False
        return {**self._hero_statistics.player_card(stats, preview), 'fields': fields, **context,
                'healthVisible': health_visible,
                'healthEffectsVisible': bool(effects_dock and active and health_visible and
                    (shields or buffs or member.get('carryingUrn') is True))}

    def fight_recap(self, preview=False):
        with self._updates:
            aliases = self._player_aliases
            if not preview and self._tournament_history is not None:
                aliases = {**aliases, **self._tournament_history.display_aliases(self._hero_source)}
            if not preview and self._directory_names and self._hero_source:
                named = with_tournament_display_names(self._hero_source, aliases, self._tournament_history,
                                                      directory=self._directory_names)
                aliases = {**aliases, **{p['name']:p['displayName'] for t in named.get('teams', [])
                                         for p in t['players'] if p.get('displayName')}}
            result = self._recap_preview if preview else self._fight_recap.state(aliases)
            return {**result, **self._overlay_context(preview)}

    def set_minimap_state(self, state):
        # This small native lifecycle stream is independent of roster/HP
        # publications, so an end cinematic cannot erase its own identity.
        with self._updates:
            previous = (self._minimap_state or {}).get('ingameHudVisible') is True
            self._minimap_state = dict(state) if isinstance(state,dict) else None
            if previous != ((self._minimap_state or {}).get('ingameHudVisible') is True):
                self._revision += 1
                self._updates.notify_all()
            if self._minimap_state is not None:
                self._minimap_status_seen = True

    def _minimap_context(self):
        with self._updates:
            status = self._minimap_state
            snapshot = self._hud_telemetry
            match = self._fight_match
            aware = self._minimap_status_seen
        now = time_ns()//1_000_000
        if status and status.get('ingameHudVisible') is True:
            return None
        if snapshot and snapshot.get('matchEnded') is True:
            return None
        selected = (snapshot.get('selected') or {}).get('player') if snapshot else None
        sides = [team['side'] for team in (snapshot.get('teams',[]) if snapshot else [])
                 if selected and any(p.get('name') == selected for p in team.get('players',[]))]
        perspective = sides[0] if len(sides)==1 else None
        if status is None:
            return ((match or 'spectator'),perspective,None,False) if not aware and snapshot and snapshot.get('teams') else None
        until = status.get('terminalUntil',0)
        terminal = type(until) is int and until > now and not status.get('ended',True)
        stamp = status.get('sampledAt')
        fresh = type(stamp) is int and -250 <= now-stamp <= 1250
        if (status.get('enabled') is not True or status.get('ended') is True or
                not isinstance(status.get('stream'),str) or type(status.get('generation')) is not int or
                not fresh and not terminal):
            return None
        # Explicit stream + generation also distinguish anonymous private
        # matches and replay seeks, even if Match ID hasn't reached the log.
        key = (match or 'spectator',status['stream'],status['generation'])
        return key,perspective,status,terminal

    @staticmethod
    def _same_minimap_context(before, after):
        def key(context):
            if context is None:
                return None
            match,perspective,status,terminal = context
            return match,perspective,terminal,tuple((status or {}).get(field)
                for field in ('enabled','visible','ended','terminalUntil'))
        return key(before) == key(after)

    def set_native_minimap_colors(self, enabled):
        with self._updates:
            self._native_minimap_colors = bool(enabled)

    def set_tournament_analytics_interval(self, seconds):
        if not valid_carousel_seconds(seconds):
            raise ValueError('Недопустимая длительность слайда.')
        with self._updates:
            if self._carousel_seconds != seconds:
                self._carousel_seconds = seconds
                self._revision += 1
                self._updates.notify_all()

    def queue_intermediate_match(self):
        with self._updates:
            snapshot = deepcopy(self._tournament_match)
            match_id = self._fight_match
            live = self._hero_source
            if (self._match_backup is None or not match_id or not snapshot or not live or
                    not any(t.get('players') for t in live.get('teams', [])) or
                    live.get('matchEnded') is True or live.get('final') is True):
                raise ValueError('Нет данных текущего незавершённого матча.')
            from .tournaments import checkpoint_context
            if context:=checkpoint_context(self._tournament_history,snapshot):
                snapshot['overlayCheckpoint']=context
        sent=self._match_backup.save_intermediate(snapshot, match_id)
        if 'overlayCheckpoint' in snapshot:
            with self._updates:
                self._overlay_checkpoints[str(match_id)]=snapshot
                self._refresh_overlay_history()
                self._revision+=1
                self._updates.notify_all()
        return sent

    def intermediate_match_page(self, query=''):
        cursor = final_match_cursor(query)
        if self._match_backup is None:
            return {'version':1,'archiveId':'0'*32,'nextCursor':cursor,'records':[]}
        return self._match_backup.intermediate_page(cursor)

    def final_match_page(self, query=''):
        cursor = final_match_cursor(query)
        if self._match_backup is None:
            return {'version': 1, 'archiveId': '0' * 32, 'nextCursor': cursor, 'records': []}
        return self._match_backup.game_final_page(cursor)

    def tournament_sync_snapshot(self):
        # The opt-in LAN feed carries only the active confirmed tournament;
        # the private local replay/backup archive remains local-only.
        from .hud_export import SCHEMA, VERSION
        from .tournament_live_context import build_context
        with self._updates:
            data = deepcopy(getattr(self._tournament_history, 'data', None))
            context = build_context(self._tournament_history,self._tournament_match,self._fight_match)
        # DSM imports the authoritative tournament objects, not duplicated
        # flattened export rows. Avoid sending each 512px logo three times.
        return {'schema': SCHEMA, 'version': VERSION, 'kind': 'all', 'current': None,
                'history': [], 'tournaments': [data] if data else [], 'rows': [context] if context else []}

    def tournament_analytics(self, preview=False):
        # Preview is intentionally real tournament data, never fabricated results.
        with self._updates:
            return {**self._analytics, **self._overlay_context(), 'language': self.language, 'carouselSeconds': self._carousel_seconds}

    def set_observer_fade_ms(self, duration):
        if not valid_fade_ms(duration):
            raise ValueError('Недопустимая длительность анимации.')
        with self._updates:
            if duration != self._observer_fade_ms:
                self._observer_fade_ms = duration
                self._revision += 1
                self._updates.notify_all()

    def set_observer_graphic(self, route, mode='summary'):
        """Operator selection shared by the desktop and composited OBS source."""
        allowed = ('/stats/', '/hero-stats/', '/player-card/', '/fight-recap/',
                   '/overview/', '/tournament-analytics/')
        if route is not None and route not in allowed:
            raise ValueError('Unknown observer graphic.')
        if mode not in ('summary', 'carousel'):
            raise ValueError('Unknown observer graphic mode.')
        with self._updates:
            if (route, mode) != (self._observer_route, self._observer_mode):
                self._observer_route, self._observer_mode = route, mode
                self._revision += 1
                self._updates.notify_all()

    def observer_graphics_state(self):
        """One multiplexed SSE for prepared pages (not six browser sockets)."""
        with self._updates:
            context = self._overlay_context()
            frames = {
                'stats': self.stats(),
                'hero-stats': self.hero_stats(),
                'player-card': self.player_card(),
                'fight-recap': self.fight_recap(),
                'tournament-analytics': self.tournament_analytics(),
            }
            # All frames carry the same palette; send large team-logo data once.
            return {'route': self._observer_route, 'mode': self._observer_mode,
                    'fadeMs': self._observer_fade_ms,
                    'context': context,
                    'frames': {name: {key: value for key, value in frame.items() if key not in context}
                               for name, frame in frames.items()}}

    def _overlay_export_data(self, scope):
        if scope == 'stats':
            return self.stats()
        if scope == 'hero-stats':
            return self.hero_stats()
        if scope == 'player-card':
            return self.player_card()
        if scope == 'fight-recap':
            return self.fight_recap()
        if scope == 'tournament-analytics':
            return self.tournament_analytics()
        if scope in ('overview', 'purchases'):
            active = self.packages.active() if self.packages else None
            return {'telemetry': self._graphics_telemetry(False),
                    'match': self.stats(), 'panel': scope,
                    **({'hud': self._state(active['id'], False, live_text=False)} if active else {})}
        raise ValueError('Неизвестный набор данных.')

    def overlay_snapshots(self):
        """One consistent read of the seven on-air datasets, without history I/O."""
        from .hud_export import OVERLAYS
        with self._updates:
            return deepcopy({name: self._overlay_export_data(name) for name in OVERLAYS})

    def export_data(self, scope='all', fmt='json'):
        from .hud_export import full_export, overlay_export, encode_export
        with self._updates:
            match_id = self._fight_match
            if scope in ('all', 'match', 'tournament'):
                current = {**self.all_stats(), 'rawTelemetry': self._hero_source, 'nativePanorama': getattr(self, '_native_panorama', None),
                           'hudTelemetry': self._hud_telemetry,
                           'tournamentMatch': self._tournament_match,
                           'overlays': {scope: self._overlay_export_data(scope) for scope in (
                               'stats', 'hero-stats', 'player-card', 'fight-recap', 'purchases', 'overview', 'tournament-analytics')},
                           'pov': self.pov_match(),
                           'broadcast': {table: self.broadcast_stats(table) for table in set(BROADCAST_ROUTES.values())}}
                current = deepcopy(current)
                tournament = deepcopy(getattr(self._tournament_history, 'data', None))
            else:
                current = deepcopy(self._overlay_export_data(scope))
        if scope not in ('all', 'match', 'tournament'):
            return encode_export(overlay_export('/' + scope + '/', current, match_id=None if scope == 'tournament-analytics' else match_id), fmt)
        if scope == 'match':
            return encode_export(full_export(current, (), ()), fmt)
        if scope == 'tournament':
            return encode_export(full_export({'tournamentAnalytics': self.tournament_analytics()}, (),
                                             (tournament,) if tournament else ()), fmt)
        # Read the archive only on explicit local export, outside the live lock.
        history = []
        if self._match_backup:
            self._match_backup.flush()
            history = self._match_backup.records()
        tournaments = list(self._tournament_provider()) if self._tournament_provider else []
        if tournament:
            tournaments = [t for t in tournaments if t and t.get('id') != tournament.get('id')] + [tournament]
        return encode_export(full_export(current, history, tournaments), fmt)

    def all_stats(self):
        with self._updates:
            return {
                'version': 1,
                'matchId': self._fight_match,
                'telemetry': self._telemetry,
                'statisticsStatus': {k:v for k,v in self.objective_status.items()
                                     if k in ('reason','decoder','nativeSeconds','latestRelaySeconds','alignedRelaySeconds','ageSeconds')},
                'match': self.stats(),
                'heroes': self.hero_stats(),
                'fightRecap': self.fight_recap(),
                'series': self._series,
            }

    def pov_match(self):
        with self._updates:
            mid = self._pov_match_id
            # Never show the previous statistics match if the independent
            # native source has already observed a host transition.
            full = make_pov_snapshot(self._hero_source if mid==self._fight_match else None, mid, None)
            prepared = []
            if self._tournament_history:
                for side in (2, 3):
                    team = self._tournament_history._side_team(side)
                    if team:
                        for player in team.get('players', ()):
                            if not player.get('archived'):
                                prepared.append({'side': side, 'team': team['name'],
                                                 'name': player.get('displayName') or player['name'],
                                                 'accountId': player.get('accountId')})
            if prepared:
                full['preparedRoster'] = prepared
            if self._pov_source is None:
                return full
            positions = make_pov_snapshot(self._pov_source, mid, None)
            if positions['status']!='live':
                return full
            # Retain complete Steam metadata only if the two sources describe
            # the exact same native order. It is optional for POV.
            if full.get('panorama_slots')==positions['panorama_slots'] and full.get('panorama_roster'):
                positions['panorama_roster']=full['panorama_roster']
            if prepared:
                positions['preparedRoster'] = prepared
            return positions

    def broadcast_stats(self, table):
        with self._updates:
            stats = self.stats()
            heroes = self.hero_stats() if table in ('players', 'lanes') else None
        return broadcast_rows(table, stats, heroes)

    def set_hero_history_enabled(self, enabled):
        with self._updates:
            self._hero_statistics.enable_history(enabled)
            self._revision += 1
            self._updates.notify_all()

    def publish_hud_settings(self):
        with self._updates:
            self._revision += 1
            self._updates.notify_all()

    def set_nickname_scale_draft(self, draft):
        with self._updates:
            self._nickname_scale_draft = draft
            self._revision += 1
            self._updates.notify_all()

    def _display_settings(self, package_id, preview=False, *, live_text=False):
        settings = self.packages.settings(package_id, preview=preview, live_text=live_text) if self.packages else None
        if settings and self.language == 'en' and (package_id in STOCK_PACKAGES or is_battle_report_id(package_id)):
            for key, russian, english in [('leftName', 'Янтарные', 'Amber'), ('rightName', 'Сапфировые', 'Sapphire')]:
                if settings.get(key) == russian and (package_id, key) not in self.explicit_team_names:
                    settings = {**settings, key: english}
        return settings

    def _state(self, package_id, preview, *, live_text=True):
        settings = self._display_settings(package_id, preview, live_text=live_text)
        if settings is None:
            return None
        # Only the shipped renderers consume this manager-wide preference;
        # never change a third-party HUD's declared settings schema.
        if package_id in STOCK_PACKAGES or is_battle_report_id(package_id):
            settings = {**settings, 'observerFadeMs': self._observer_fade_ms}
        if not preview and 'showPurchaseHistory' in settings:
            settings = {**settings, 'showPurchaseHistory': self._purchase_setting(package_id, settings)}
        if self._series is not None:
            settings = {**settings, 'series': self._series}
        if not preview and self._tournament_history is not None:
            for side, prefix in ((2, 'left'), (3, 'right')):
                if name := self._tournament_history.team_name(side):
                    settings = {**settings, prefix + 'Name': name}
                settings = {**settings, prefix + 'Logo': self._tournament_history.team_logo(side)}
        state = {
            'preview': preview, 'telemetry': self._graphics_telemetry(preview, live_text=live_text),
            'settings': settings, 'opacity': self.packages.opacity, **self._pov_state(),
            **({'ingameHudVisible': True} if not preview and
               (self._minimap_state or {}).get('ingameHudVisible') is True else {}),
        }
        package = self.packages.active(package_id)
        if (package_id == 'battle-report-stock-8703' and not preview and self._observer_route == '/fight-recap/'
                and 'feed' not in (package or {}).get('layout', {})):
            state['settings'] = {**settings, 'reserveFightRecap': True}
        if package and package.get('studio'):
            state['studioRevision'] = package['revision']
        return state

    def stats_asset(self, path):
        if is_stats_asset(path):
            return self._route(urlsplit(path))
        return None

    def events(self, request, state, *, stopped=lambda: False, minimum_interval=0, named_heartbeat=False):
        if state() is None:
            request.send_error(404)
            return
        request.connection.settimeout(3)
        request.send_response(200)
        request.send_header('Content-Type', 'text/event-stream; charset=utf-8')
        request.send_header('Cache-Control', 'no-store')
        request.send_header('Cross-Origin-Resource-Policy', 'same-origin')
        request.end_headers()
        previous = None
        heartbeat = monotonic()
        while not self._closing and not stopped():
            with self._updates:
                revision = self._revision
                snapshot = state()
            if snapshot is None:
                return
            payload, _ = self._json(snapshot)
            now = monotonic()
            try:
                if payload != previous:
                    request.wfile.write(b'data: ' + payload + b'\n\n')
                    previous, heartbeat = payload, now
                elif now - heartbeat >= 5:
                    request.wfile.write(b'event: heartbeat\ndata: {}\n\n' if named_heartbeat else b': heartbeat\n\n')
                    heartbeat = now
                request.wfile.flush()
            except OSError:
                return
            with self._updates:
                if minimum_interval:
                    # Prepared graphics are deliberately coalesced to a bounded
                    # 6.7 Hz, even if Panorama emits many telemetry revisions.
                    self._updates.wait_for(lambda: self._closing or stopped(), timeout=minimum_interval)
                else:
                    self._updates.wait_for(lambda: self._closing or stopped() or revision != self._revision, timeout=0.2)

    def set_language(self, language):
        self.language = 'en' if language == 'en' else 'ru'

    def _route(self, address):
        path = address.path
        if path == '/hud-language.json':
            return self._json({'language': self.language})
        if path == '/doa-objective-status':
            return self._json(self.objective_status)
        if path == '/doa-telemetry':
            return self._json(self.telemetry)
        if path == FINAL_MATCHES_ROUTE:
            return self._json(self.final_match_page(address.query))
        if path == INTERMEDIATE_MATCHES_ROUTE:
            return self._json(self.intermediate_match_page(address.query))
        if path == '/api/v1/tournament-sync':
            return self._json(self.tournament_sync_snapshot())
        if path == '/api/v1/export':
            query = parse_qs(address.query)
            scope, fmt = query.get('scope', ['all']), query.get('format', ['json'])
            if len(scope) != 1 or len(fmt) != 1:
                raise ValueError('Недопустимый запрос экспорта.')
            return self.export_data(scope[0], fmt[0])
        if path == OVERLAYS_ROUTE:
            return self._json(self.overlay_snapshots())
        if path == '/api/v1/observer-graphics':
            return self._json(self.observer_graphics_state())
        if path == ALL_STATS_ROUTE:
            return self._json(data_query(self.all_stats(), address.query))
        if path == POV_MATCH_ROUTE:
            return self._json(self.pov_match())
        if path in STATS_READERS:
            read = getattr(self, STATS_READERS[path])
            return self._json(read(parse_qs(address.query).get('preview') == ['1']))
        if path in BROADCAST_ROUTES:
            return self._json(self.broadcast_stats(BROADCAST_ROUTES[path]))
        if self.packages is None:
            return None
        if path=='/hud-editor/minimap-preview.png':
            query=parse_qs(address.query)
            if query.get('preview')!=['1']:return None
            background=query.get('background')!=['0']
            contour=query.get('contour')==['1']
            numbers=query.get('numbers',['off'])[0]
            if numbers not in ('off','overlay','replace'):return None
            colors=None
            if query.get('colors')==['hud']:
                pair=tuple(query.get(key,[''])[0] for key in ('left','right'))
                if not all(re.fullmatch(r'#[0-9a-fA-F]{6}',c) for c in pair):return None
                colors=pair
            return minimap_editor_preview(background,contour,numbers,colors),'image/png'
        if path in ('/hud-minimap.png','/hud-minimap-transition'):
            active = self.packages.active() or {}
            settings = self.packages.settings(active.get('id'))
            if settings is None:
                return None
            colors = None if self._native_minimap_colors else (
                settings.get('leftColor', '#efad45'), settings.get('rightColor', '#94b8ff'))
            transition = path == '/hud-minimap-transition'
            if not transition and parse_qs(address.query).get('preview') == ['1']:
                return minimap_preview(colors),'image/png'
            context = self._minimap_context()
            if self._minimap is None or context is None:
                return self._json({'image':None}) if transition else None
            match,perspective,status,terminal = context
            if transition:
                # During live play the active HUD warms only the existing
                # verified native crop. Never overlay a second live map.
                if status is None:
                    return self._json({'image':None})
                if status.get('visible') is True:
                    # Multiple active/OBS clients share one bounded warmup.
                    key = (match,perspective,colors)
                    now = monotonic()
                    with self._updates:
                        warm = key != self._minimap_warm_key or now >= self._minimap_warm_at
                        if warm:
                            self._minimap_warm_key = key
                            self._minimap_warm_at = now + .5
                    if warm:
                        self._minimap.frame(match,perspective,colors)
                    return self._json({'image':None})
                if not terminal:
                    return self._json({'image':None})
                held = self._minimap.transition_frame(match,perspective,colors)
                # Recheck lifecycle after capture/foreground validation: a
                # concurrent confirmed end or match switch must win.
                if held is None or not self._same_minimap_context(context,self._minimap_context()):
                    return self._json({'image':None})
                data,rect = held
                return self._json({'image':'data:image/png;base64,'+b64encode(data).decode('ascii'),
                                   'rect':rect,'expiresAt':status['terminalUntil']})
            if status is not None and status.get('visible') is not True:
                held = self._minimap.transition_frame(match,perspective,colors) if terminal else None
                data = held[0] if held else None
            else:
                data = self._minimap.frame(match,perspective,colors)
            if not self._same_minimap_context(context,self._minimap_context()):
                return None
            return (data,'image/png') if data else None
        if path.startswith('/game-icons/'):
            name = path.removeprefix('/game-icons/')
            if name == 'catalog.json':
                catalog = json.loads((self._game_icons / name).read_text(encoding='utf-8'))
                if isinstance(catalog.get('items'), list):
                    fallback = json.loads((WEB_ROOT / 'item-tiers.json').read_text(encoding='utf-8'))['tiers']
                    catalog['itemTiers'] = {
                        **{str(item): fallback[str(item)] for item in catalog['items'] if str(item) in fallback},
                        **catalog.get('itemTiers', {}),
                    }
                return self._json(catalog)
            if re.fullmatch(r'icons-[0-9a-f]{16}\.webp', name):
                return (self._game_icons / name).read_bytes(), 'image/webp'
            return None
        if path in WEB_FILES:
            filename, kind = WEB_FILES[path]
            return localize((WEB_ROOT / filename).read_bytes(), kind, self.language), kind
        if path == '/api/v1/huds/active':
            package = parse_qs(address.query).get('package', [None])[0]
            active = self.packages.active(package)
            return self._json({**active, 'observerRevision': self._observer_revision}) if active is not None else None
        if path.startswith('/api/v1/huds/') and path.endswith('/state'):
            package_id = path.removeprefix('/api/v1/huds/').removesuffix('/state')
            preview = parse_qs(address.query).get('preview') == ['1']
            state = self._state(package_id, preview)
            if state is not None:
                return self._json(state)
        if path.startswith('/hud/packages/'):
            package_id, slash, asset = path.removeprefix('/hud/packages/').partition('/')
            if slash:
                name = unquote(asset) or 'index.html'
                data = self.packages.asset(package_id, name)
                if data is not None:
                    kind = WEB_TYPES.get(PurePosixPath(name).suffix.lower()) or guess_type(name)[0]
                    kind = kind or 'application/octet-stream'
                    if kind.startswith('text/') or kind == 'application/json':
                        kind += '; charset=utf-8'
                    if (package_id in STOCK_PACKAGES or is_battle_report_id(package_id)) and (kind.startswith('text/') or 'javascript' in kind):
                        data = localize(data, kind, self.language)
                    return data, kind
        return None

    @staticmethod
    def _json(value):
        return json.dumps(value).encode('utf-8'), 'application/json'

    def close(self):
        with self._updates:
            self._closing = True
            self._updates.notify_all()
        self._server.shutdown()
        self._server.server_close()
        if self._final_winner is not None:
            self._final_winner.close()
        if self._match_backup is not None:
            self._match_backup.close()
