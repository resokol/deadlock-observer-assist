"""Shared participant catalog; tournament registrations retain their own historical IDs."""

from copy import deepcopy
import json
from pathlib import Path
from uuid import uuid4

from .tournaments import (
    _account, _name, validate_team_logo, validate_tournament, player_team_chain,
)


def _optional(value, limit=120):
    result = str(value or '').strip()
    if len(result) > limit:
        raise ValueError('Слишком длинное значение.')
    return result


def _country(value):
    code = _optional(value, 2).upper()
    if code and (len(code) != 2 or not code.isascii() or not code.isalpha()):
        raise ValueError('Укажите двухбуквенный код страны (ISO).')
    return code


def _find(rows, ident):
    return next((r for r in rows if r['id'] == ident), None)


class BroadcastDirectory:
    """One editable directory shared by all tournaments in the existing SQLite file.

    Links reference local registration IDs rather than changing them. Historic
    match and pending-result records consequently remain valid after migration.
    """

    def __init__(self, store):
        self.store = store
        self._snapshot_cache=None
        self._snapshot_revision=None
        with store._lock, store._db:
            store._db.execute('CREATE TABLE IF NOT EXISTS broadcast_directory (id INTEGER PRIMARY KEY CHECK(id=1), payload TEXT NOT NULL)')
            self._merge_existing(self._read())

    def _read(self):
        row = self.store._db.execute('SELECT payload FROM broadcast_directory WHERE id=1').fetchone()
        return json.loads(row[0]) if row else {'teams': [], 'players': [], 'teamLinks': {}, 'playerLinks': {}}

    def _write(self, data):
        self._snapshot_cache=None
        self.store._db.execute('INSERT INTO broadcast_directory VALUES (1,?) ON CONFLICT(id) DO UPDATE SET payload=excluded.payload',
                               (json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(',', ':')),))

    @staticmethod
    def _key(tid, ident):
        return f'{tid}/{ident}'

    def _merge_existing(self, data):
        changed = False
        for tid, _ in self.store.list():
            tournament = self.store.get(tid)
            for old in tournament['teams']:
                link = self._key(tid, old['id'])
                team = _find(data['teams'], data['teamLinks'].get(link))
                if team is None:
                    team = next((t for t in data['teams'] if t['name'].casefold() == old['name'].casefold()), None)
                    if team is None:
                        team = {'id': uuid4().hex, 'name': old['name'], 'shortName': '', 'country': '',
                                'logo': old.get('logo'), 'archived': bool(old.get('archived'))}
                        data['teams'].append(team)
                    if not old.get('archived'):
                        team['archived'] = False
                    data['teamLinks'][link] = team['id']
                    changed = True
                for member in old['players']:
                    link = self._key(tid, member['id'])
                    account = _account(member.get('accountId'))
                    player = _find(data['players'], data['playerLinks'].get(link))
                    if player is None:
                        if account:
                            player = next((p for p in data['players'] if p['accountId'] == account), None)
                        else:
                            player = next((p for p in data['players'] if p['teamId'] == team['id'] and not p['accountId']
                                           and p['nickname'].casefold() == (member.get('displayName') or member['name']).casefold()), None)
                        if player is None:
                            player = {'id': uuid4().hex, 'nickname': member.get('displayName') or member['name'],
                                      'accountId': account, 'teamId': team['id'], 'firstName': '', 'lastName': '',
                                      'country': '', 'photo': None, 'coach': False, 'archived': bool(member.get('archived'))}
                            data['players'].append(player)
                        if not member.get('archived'):
                            player['archived'] = False
                        data['playerLinks'][link] = player['id']
                        changed = True
                    elif not player['accountId'] and account and not any(p['accountId'] == account for p in data['players']):
                        player['accountId'] = account
                        changed = True
        if changed:
            self._write(data)
        return data

    def snapshot(self):
        with self.store._lock, self.store._db:
            revision=self.store._db.total_changes
            if self._snapshot_cache is None or self._snapshot_revision!=revision:
                self._snapshot_cache=self._merge_existing(self._read())
                self._snapshot_revision=self.store._db.total_changes
            return deepcopy(self._snapshot_cache)

    def teams(self):
        return [v for v in self.snapshot()['teams'] if not v.get('archived')]

    def players(self):
        return [v for v in self.snapshot()['players'] if not v.get('archived')]

    @staticmethod
    def _save_team(data, values, ident=None):
        name = _name(values.get('name'))
        if any(t['id'] != ident and t['name'].casefold() == name.casefold() for t in data['teams']):
            raise ValueError('Команда с таким названием уже существует.')
        team = _find(data['teams'], ident) if ident else None
        if ident and team is None:
            raise ValueError('Команда не найдена.')
        if team is None:
            team = {'id': uuid4().hex, 'logo': None}
            data['teams'].append(team)
        team.update(name=name, shortName=_optional(values.get('shortName'), 30),
                    country=_country(values.get('country')), archived=False)
        if 'logo' in values:
            team['logo'] = validate_team_logo(values['logo'])
        return team['id']

    @staticmethod
    def _save_player(data, values, ident=None):
        nickname = _name(values.get('nickname'))
        if len(nickname) > 80:
            raise ValueError('Ник должен быть не длиннее 80 символов.')
        account = _account(values.get('accountId'))
        team = values.get('teamId') or None
        if team and not any(t['id'] == team and not t.get('archived') for t in data['teams']):
            raise ValueError('Выберите существующую команду.')
        if account and any(p['id'] != ident and p['accountId'] == account for p in data['players']):
            raise ValueError('Этот Steam ID уже есть в каталоге.')
        player = _find(data['players'], ident) if ident else None
        if ident and player is None:
            raise ValueError('Игрок не найден.')
        if player is not None and player['accountId'] and account != player['accountId']:
            raise ValueError('Подтверждённый Steam ID игрока нельзя заменить.')
        if player is None:
            player = {'id': uuid4().hex, 'photo': None}
            data['players'].append(player)
        role=values.get('role') or ('coach' if values.get('coach') else 'player')
        if role not in ('player','reserve','coach','manager'):
            raise ValueError('Неизвестная роль игрока.')
        player.update(nickname=nickname, accountId=account, teamId=team,
                      firstName=_optional(values.get('firstName')), lastName=_optional(values.get('lastName')),
                      country=_country(values.get('country')), coach=role in ('coach','manager'), role=role, archived=False)
        if 'photo' in values:
            player['photo'] = validate_team_logo(values['photo'])
        return player['id']

    def _propagate_metadata(self,data):
        for tid,_ in self.store.list():
            tournament=self.store.get(tid)
            original=deepcopy(tournament)
            for local in tournament['teams']:
                team=_find(data['teams'],data['teamLinks'].get(self._key(tid,local['id'])))
                if team is not None and not local.get('archived'):
                    local['name']=team['name']
                    if team.get('logo'):local['logo']=team['logo']
                    else:local.pop('logo',None)
                for player in local['players']:
                    profile=_find(data['players'],data['playerLinks'].get(self._key(tid,player['id'])))
                    if profile is not None and not player.get('archived'):
                        player['displayName']=profile['nickname']
            if tournament!=original:
                validate_tournament(tournament)
                self.store._write(tournament)

    def save_team(self, values, ident=None):
        with self.store._lock, self.store._db:
            data = self._merge_existing(self._read())
            result = self._save_team(data, values, ident)
            self._propagate_metadata(data)
            self._write(data)
            return result

    def save_player(self, values, ident=None):
        with self.store._lock, self.store._db:
            data = self._merge_existing(self._read())
            result = self._save_player(data, values, ident)
            self._propagate_metadata(data)
            self._write(data)
            return result

    def archive(self,kind,ident):
        self.archive_many(kind,[ident])

    def archive_many(self,kind,identifiers):
        if kind not in ('teams','players'):raise ValueError('Неизвестный каталог.')
        ids=set(identifiers)
        if not ids:return
        with self.store._lock,self.store._db:
            data=self._merge_existing(self._read())
            chosen=[r for r in data[kind] if r['id'] in ids]
            if len(chosen)!=len(ids):raise ValueError('Запись не найдена.')
            if kind=='teams':
                # Archive catalog teams without destroying player profiles or
                # frozen tournament registrations.
                for player in data['players']:
                    if player['teamId'] in ids:player['teamId']=None
            for row in chosen:row['archived']=True
            self._write(data)

    def catalog_team(self, tournament_id, registration_id, data=None):
        data = data or self.snapshot()
        return data['teamLinks'].get(self._key(tournament_id, registration_id))

    def tournament_members(self, tournament_id):
        data = self.snapshot()
        old = self.store.get(tournament_id)
        return [data['teamLinks'][self._key(tournament_id, t['id'])] for t in (old or {}).get('teams', [])
                if not t.get('archived') and self._key(tournament_id, t['id']) in data['teamLinks']]

    def assign(self, tournament_id, team_ids, *, lineups=None):
        """Apply current registrations, preserving archived identities and team chains.

        A roster is frozen for each recorded match by the existing result
        store. Explicitly selected Quick rosters override the catalog for this
        tournament; unselected members remain archived for historic matches.
        """
        if len(set(team_ids)) != len(team_ids):
            raise ValueError('Команды не должны повторяться.')
        with self.store._lock, self.store._db:
            data = self._merge_existing(self._read())
            tournament = self.store._require(tournament_id)
            result=self._assign_locked(data,tournament,team_ids,lineups)
            self.store._write(tournament)
            self._write(data)
            return result

    def create_tournament(self,name,team_ids,prepare,*,lineups=None):
        if len(set(team_ids))!=len(team_ids):
            raise ValueError('Команды не должны повторяться.')
        with self.store._lock,self.store._db:
            data=self._merge_existing(self._read())
            tournament={'id':uuid4().hex,'name':_name(name),'teams':[],'matches':[],
                        'seriesPoints':{'win':3,'loss':0}}
            local=self._assign_locked(data,tournament,team_ids,lineups)
            prepare(tournament,local)
            validate_tournament(tournament)
            self.store._write(tournament)
            self._write(data)
            return tournament['id']

    def _assign_locked(self,data,tournament,team_ids,lineups):
        tournament_id=tournament['id']
        selected = {}
        for ident in team_ids:
            team = _find(data['teams'], ident)
            if not team or team.get('archived'):
                raise ValueError('Выберите активные команды.')
            local = next((t for t in tournament['teams']
                          if self.catalog_team(tournament_id, t['id'], data) == ident), None)
            if local is None:
                local = {'id': uuid4().hex, 'players': [], 'name': team['name']}
                tournament['teams'].append(local)
                data['teamLinks'][self._key(tournament_id, local['id'])] = ident
            local.update(name=team['name'], archived=False)
            if team.get('logo'):
                local['logo'] = team['logo']
            else:
                local.pop('logo', None)
            selected[ident] = local
        for team in tournament['teams']:
            if team not in selected.values():
                team['archived'] = True

        targets = {}
        for ident, local in selected.items():
            wanted = None if lineups is None else set(lineups[ident])
            for player in data['players']:
                if player.get('archived') or player['coach'] or player['teamId'] != ident:
                    continue
                if wanted is None or player['id'] in wanted:
                    targets[player['id']] = (local, player)
            if wanted is not None and wanted != {p for p, (t, _) in targets.items() if t is local}:
                raise ValueError('В составе есть игрок другой команды или тренер.')
        local_players = {}
        for team in tournament['teams']:
            for player in team['players']:
                ident = data['playerLinks'].get(self._key(tournament_id, player['id']))
                if ident and (ident not in local_players or not player.get('archived')):
                    local_players[ident] = (team, player)
                player['archived'] = True
        moves = []
        for ident, (target, profile) in targets.items():
            located = local_players.get(ident)
            if located and located[0] is not target and located[1].get('accountId'):
                moves.append({'playerId': located[1]['id'], 'fromTeamId': located[0]['id'], 'toTeamId': target['id']})
        if moves:
            self.store._apply_roster_transfers(tournament_id, tournament, moves, None)
        for ident, (target, profile) in targets.items():
            located = local_players.get(ident)
            account = profile['accountId']
            member = located[1] if located and (located[0] is target or any(m['playerId'] == located[1]['id'] for m in moves)) else None
            if member is None:
                member = {'id': uuid4().hex, 'name': profile['nickname'], 'accountId': account}
                target['players'].append(member)
                data['playerLinks'][self._key(tournament_id, member['id'])] = ident
            if member['accountId'] not in (None, account):
                raise ValueError('Steam ID регистрации не совпадает с каталогом.')
            member['accountId'] = account
            member['archived'] = False
            member['displayName'] = profile['nickname']
            if account:
                member['accountOnly'] = True
        validate_tournament(tournament)
        return {ident: team['id'] for ident, team in selected.items()}

    def import_swiss_setup(self,setup,teams,pairs,dates,players=None):
        """Import the user's complete prepared Swiss setup in one transaction."""
        from .broadcast_competition import configure_swiss,add_swiss_round,resolve_series
        with self.store._lock,self.store._db:
            catalog=self._merge_existing(self._read())
            name=_name(setup['name'])
            existing=next((tid for tid,title in self.store.list() if title.casefold()==name.casefold()),None)
            if existing:
                tournament=self.store.get(existing)
                names={t['id']:t['name'] for t in tournament['teams']}
                first=[(names.get(s['teams'][0]),names.get(s['teams'][1])) for s in resolve_series(tournament) if s.get('swissRound')==1]
                if first!=[tuple(p) for p in pairs]:
                    raise ValueError('Турнир с таким названием уже существует. Импорт не изменил его.')
            ids={}
            for values in teams:
                name_key=_name(values['name'])
                team=next((t for t in catalog['teams'] if t['name'].casefold()==name_key.casefold()),None)
                if team:
                    # Blank template cells must not erase an existing logo or metadata.
                    team_id=self._save_team(catalog,{**team,**{k:v for k,v in values.items() if v}},team['id'])
                else:team_id=self._save_team(catalog,values)
                ids[name_key]=team_id
            if players:
                self._import_rows_locked(catalog,'players',players)
            if existing:
                # Re-import of a prepared schedule never changes played series.
                # New catalogs / logos can be added to the same tournament.
                tournament=self.store.get(existing)
                if players:self._assign_locked(catalog,tournament,list(ids.values()),None)
                else:self._propagate_metadata(catalog);tournament=self.store.get(existing)
                if setup.get('logo'):tournament['logo']=validate_team_logo(setup['logo'])
                self.store._write(tournament);self._write(catalog)
                return existing
            tournament={'id':uuid4().hex,'name':name,'teams':[],'matches':[],'seriesPoints':{'win':3,'loss':0}}
            local=self._assign_locked(catalog,tournament,list(ids.values()),None)
            if setup.get('logo'):tournament['logo']=validate_team_logo(setup['logo'])
            config={k:v for k,v in setup.items() if k not in ('name','swiss_slots','playoff_slots','logo')}
            configure_swiss(tournament,**config)
            if setup.get('swiss_slots'):
                tournament['competition']['swissSlots']=setup['swiss_slots']
            if setup.get('playoff_slots'):
                tournament['competition']['playoffSlots']=setup['playoff_slots']
            resolved=[(local[ids[a]],local[ids[b]] if b else None) for a,b in pairs]
            add_swiss_round(tournament,resolved,dates)
            validate_tournament(tournament)
            self.store._write(tournament);self._write(catalog)
            return tournament['id']

    def import_group_setup(self,setup,teams,series,players=None):
        """Create a new group tournament snapshot, without changing older registrations.

        Shared account identities are reused, but the imported roster describes
        this event, not necessarily the player's present-day catalog team.
        """
        from .broadcast_competition import configure_plan, direct
        with self.store._lock,self.store._db:
            catalog=self._merge_existing(self._read())
            name=_name(setup['name'])
            if any(title.casefold()==name.casefold() for _,title in self.store.list()):
                raise ValueError('Турнир с таким названием уже существует. Импорт не изменил его.')
            previous=deepcopy(catalog)
            ids={}
            for values in teams:
                key=_name(values['name'])
                existing=next((t for t in catalog['teams'] if t['name'].casefold()==key.casefold()),None)
                if key in ids:raise ValueError('Команда повторяется.')
                ids[key]=self._save_team(catalog,{**(existing or {}),**{k:v for k,v in values.items() if v}},existing['id'] if existing else None)
            lineups={ident:[] for ident in ids.values()} if players else None
            if players:
                accounts=[_account(p.get('accountId')) for p in players]
                present=[a for a in accounts if a]
                if len(set(present))!=len(present):raise ValueError('Один Steam ID повторяется в составе турнира.')
                self._import_rows_locked(catalog,'players',players)
                for values,account in zip(players,accounts):
                    team=next((ident for title,ident in ids.items() if title.casefold()==str(values.get('teamName','')).strip().casefold()),None)
                    if team is None:raise ValueError('Игрок не относится к команде этого турнира.')
                    prof=next((p for p in catalog['players'] if p['accountId']==account),None) if account else next(
                        (p for p in catalog['players'] if not p['accountId'] and p['teamId']==team and p['nickname'].casefold()==_name(values['nickname']).casefold()),None)
                    if prof is None or prof['teamId']!=team:raise ValueError('Не удалось сопоставить состав турнира.')
                    if not prof['coach']:lineups[team].append(prof['id'])
            tournament={'id':uuid4().hex,'name':name,'teams':[],'matches':[],'seriesPoints':setup['points']}
            local=self._assign_locked(catalog,tournament,list(ids.values()),lineups)
            if setup.get('logo'):tournament['logo']=validate_team_logo(setup['logo'])
            groups={}
            for row in series:
                for team in row['teams']:
                    if team not in ids:raise ValueError('Команда из расписания отсутствует в каталоге турнира.')
                    members=groups.setdefault(row['group'],[])
                    ident=local[ids[team]]
                    if ident not in members:members.append(ident)
            config={k:setup[k] for k in ('group_best_of','advancing','playoff_format','playoff_best_of','draw_points')}
            configure_plan(tournament,list(groups.items()),**config)
            plan=tournament['competition']
            by_pair={frozenset(slot['team'] for slot in s['slots']):s for s in plan['series']}
            used=set();ordered=[]
            for row in series:
                a,b=(local[ids[t]] for t in row['teams'])
                key=frozenset((a,b))
                if key in used or key not in by_pair:raise ValueError('Пара повторяется или не принадлежит группе.')
                used.add(key)
                s=by_pair[key]
                s.update(slots=[direct(a),direct(b)],label=row['label'],date=row['date'],score=list(row['score']))
                ordered.append(s)
            if used!=set(by_pair):raise ValueError('Расписание должно содержать все пары кругового этапа.')
            plan['series']=ordered
            if setup.get('playoff_slots'):
                plan['playoffSlots']=setup['playoff_slots']
                plan['playoffSlotFormats']=setup['playoff_formats']
            # Do not move a previously registered player to an older event's
            # team, rename them, or overwrite the shared catalog's saved logos.
            # The new tournament's own registration already contains its roster.
            for kind,fields in (('teams',('shortName','country','logo')),('players',('accountId','firstName','lastName','country','photo'))):
                prior={r['id']:r for r in previous[kind]}
                for i,row in enumerate(catalog[kind]):
                    if row['id'] in prior:
                        base=prior[row['id']]
                        catalog[kind][i]={**base,**{k:row[k] for k in fields if not base.get(k) and row.get(k)}}
            validate_tournament(tournament)
            self.store._write(tournament);self._write(catalog)
            return tournament['id']

    def import_rows(self, kind, rows):
        """Validate a full Excel import before committing any row."""
        with self.store._lock, self.store._db:
            data = self._merge_existing(self._read())
            self._import_rows_locked(data,kind,rows)
            self._propagate_metadata(data)
            self._write(data)

    def _import_rows_locked(self,data,kind,rows):
        for row in rows:
            if kind == 'teams':
                existing = next((t for t in data['teams'] if t['name'].casefold() == str(row['name']).strip().casefold()), None)
                self._save_team(data, row, existing['id'] if existing else None)
            else:
                values = dict(row)
                team_name = str(values.pop('teamName') or '').strip()
                team = next((t for t in data['teams'] if t['name'].casefold() == team_name.casefold() and not t.get('archived')), None)
                if team_name and team is None:
                    raise ValueError('Команда из Excel отсутствует в каталоге: '+team_name)
                values['teamId'] = team['id'] if team else None
                account = _account(values.get('accountId'))
                existing = next((p for p in data['players'] if account and p['accountId'] == account), None)
                if existing is None:
                    candidates = [p for p in data['players'] if not p['accountId'] and p['teamId'] == values['teamId']
                                  and p['nickname'].casefold() == str(values['nickname']).strip().casefold()]
                    if len(candidates) > 1:
                        raise ValueError('Неоднозначный ник без Steam ID.')
                    existing = candidates[0] if candidates else None
                self._save_player(data, {**(existing or {}), **values}, existing['id'] if existing else None)
