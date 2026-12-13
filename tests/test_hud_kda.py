from observer_assist.hud_kda import fill_kda, use_current_team_kills
from observer_assist.panorama_health import PanoramaHealthLog


def test_backfill_only_uses_the_same_roster_and_never_uses_future_stats():
    native = {
        'gameClock': '17:12',
        'teams': [{'side': side, 'kills': 0, 'netWorth': '99k',
                   'players': [{'name': f'{side}-{i}', 'kills': 0, 'deaths': 0, 'assists': 0}
                               for i in range(6)]} for side in (2, 3)],
        'selected': {'hp': 735, 'abilitySlots': [{'cooldown': 3}]},
    }
    past = {'gameSeconds': 1031.25, 'players': [
        {'team': team['side'], 'name': player['name'], 'kills': 3, 'deaths': 2, 'assists': 8}
        for team in native['teams'] for player in team['players']
    ]}
    future = {'gameSeconds': 1033, 'players': [{**row, 'kills': 9} for row in past['players']]}
    assert fill_kda(native, [future]) is native
    patched = fill_kda(native, [past, future])
    assert patched['teams'][0]['kills'] == 18
    assert patched['teams'][0]['netWorth'] == '99k'
    assert patched['teams'][0]['players'][0]['kills'] == 3
    assert patched['selected'] == native['selected']
    assert fill_kda(native, [{**past, 'players': past['players'][:-1]}]) is native
    assert fill_kda({**native, 'gameClock': '18:00'}, [past, future])['teams'][0]['kills'] == 0


def test_selected_streak_comes_only_from_the_matched_replay_player():
    native = {
        'gameClock': '05:10',
        'teams': [{'side': team, 'players': [{'name': f'{team}-{i}'} for i in range(6)]} for team in (2, 3)],
        'selected': {'player': '3-0', 'hp': 19, 'maxHp': 100},
    }
    rows = [
        {'team': team['side'], 'name': player['name'], 'kills': 7, 'deaths': 1, 'assists': 2}
        for team in native['teams'] for player in team['players']
    ]
    rows[0]['killStreak'] = 6
    assert 'killStreak' not in fill_kda(native, [{'gameSeconds': 309, 'players': rows}])['selected']
    rows[6]['killStreak'] = 0
    state = fill_kda(native, [{'gameSeconds': 309, 'players': rows}])
    assert state['selected']['killStreak'] == 0
    assert state['teams'][0]['players'][0]['killStreak'] == 6


def test_new_roster_total_replaces_a_stale_native_team_label():
    data = {'teams': [{'side': 2, 'kills': 34, 'players': [{'kills': 0} for _ in range(6)]}]}
    assert use_current_team_kills(data)['teams'][0]['kills'] == 0
    assert data['teams'][0]['kills'] == 34


def test_purchase_order_and_notification_follow_the_observed_match_clock():
    native = {'gameClock': '05:10', 'sampledAt': 1_800_000_000_000,
              'selected': {'player': '3-0', 'hp': 19, 'maxHp': 100},
              'teams': [{'side': team, 'players': [{'name': f'{team}-{i}'} for i in range(4)]}
                        for team in (2, 3)]}
    players = [{'team': team['side'], 'name': player['name'], 'kills': 0, 'deaths': 0, 'assists': 0}
               for team in native['teams'] for player in team['players']]
    old = dict(id='m:p:1', itemId=20, gameSeconds=255)
    latest = dict(id='m:p:2', itemId=21, gameSeconds=307.5)
    players[4]['purchaseHistory'] = [old, latest, dict(id='skill', itemId=40, gameSeconds=309),
                                     dict(id='future', itemId=20, gameSeconds=311)]
    state = fill_kda(native, [{'gameSeconds': 309.5, 'players': players}], {20: 'First', 21: 'Second'})
    history = [{**old, 'name': 'First'}, {**latest, 'name': 'Second'}]
    assert state['teams'][1]['players'][0]['purchaseHistory'] == history
    assert state['selected']['purchaseHistory'] == history
    assert state['selected']['itemPurchase'] == {**history[-1], 'at': native['sampledAt'] - 2500}


def test_log_follows_broadcast_changes_without_reusing_an_old_match(tmp_path):
    path = tmp_path / 'console.log'
    url = 'http://dist1-ord1.steamcontent.com/tv/12345_6789'
    path.write_text('[HostStateManager] Host activate: Playing Broadcast (' + url + ')\n')
    reader = PanoramaHealthLog(path)
    assert reader.broadcast_url == url
    with path.open('a') as stream:
        stream.write('[HostStateManager] Host activate: hideout\n')
    reader.poll()
    assert reader.broadcast_url is None


def test_reopening_manager_finds_the_broadcast_in_a_long_active_console_log(tmp_path):
    path = tmp_path / 'console.log'
    url = 'https://dist1-ord1.steamcontent.com/tv/141234639_123'
    with path.open('wb') as log:
        log.write(f'[HostStateManager] Host activate: Playing Broadcast ({url})\n'.encode())
        log.seek(20 * 1024 * 1024)
        log.write(b'\n[Panorama] active')
    assert PanoramaHealthLog(path).broadcast_url == url


def test_live_stats_keep_source_tv_healing_and_objective_damage():
    from observer_assist.match_stats import match_stats

    native = {
        'gameClock': '05:10',
        'teams': [{'side': side, 'players': [{'name': f'{side}-{i}'} for i in range(4)]}
                  for side in (2, 3)],
    }
    players = [{'team': team['side'], 'name': player['name'], 'kills': 0, 'deaths': 0, 'assists': 0}
               for team in native['teams'] for player in team['players']]
    players[0].update(heroHealing=0, selfHealing=120, objectiveDamage=1234)
    players[1].update(heroHealing=None, objectiveDamage=-1)
    snapshot = match_stats(fill_kda(native, [{'gameSeconds': 309, 'players': players}]))
    first, second, *_ = snapshot['teams'][0]['players']
    assert (first['heroHealing'], first['selfHealing'], first['objectiveDamage']) == (0, 120, 1234)
    assert 'heroHealing' not in second
    assert 'objectiveDamage' not in second


def test_each_player_keeps_equipped_abilities_and_only_complete_investment_estimates():
    teams = [{'side': side, 'players': [{'name': f'{side}-{i}'} for i in range(4)]} for side in (2, 3)]
    rows = [{'team': t['side'], 'name': p['name'], 'kills': 0, 'deaths': 0, 'assists': 0}
            for t in teams for p in t['players']]
    rows[0].update(netWorth=0, ownedItems=[], loadout=[{'slot': 0, 'id': 42}])
    rows[1].update(ownedItems=[100, 999])
    rows[4].update(netWorth=2450, ownedItems=[100, 200], loadout=[{'slot': 2, 'id': 45, 'level': 1}])
    state = fill_kda({'matchId': '123', 'teams': teams, 'gameClock': '00:12', 'selected': {'player': '3-0'}},
                     [{'matchId': '123', 'gameSeconds': 12, 'players': rows}], item_economy={
                         '100': {'category': 'weapon', 'cost': 800}, '200': {'category': 'spirit', 'cost': 1600}})
    first, partial, missing, _ = state['teams'][0]['players']
    assert first['loadout'] == rows[0]['loadout']
    assert first['netWorth'] == 0
    assert first['estimatedInvestment'] == {'weapon': 0, 'vitality': 0, 'spirit': 0}
    assert 'estimatedInvestment' not in partial and 'estimatedInvestment' not in missing
    selected = state['teams'][1]['players'][0]
    assert selected['netWorth'] == 2450
    assert selected['loadout'] == state['selected']['loadout'] == rows[4]['loadout']
    assert selected['estimatedInvestment'] == state['selected']['estimatedInvestment'] == {
        'weapon': 800, 'vitality': 0, 'spirit': 1600}


def test_normalized_name_and_side_match_selected_investment_and_unknown_upgrade_subtotals():
    teams = [{'side': side, 'players': [{'name': 'Twin' if i == 0 else f'{side}-{i}'} for i in range(4)]}
             for side in (2,3)]
    teams[0]['players'][1]['name'] = 'Éva'
    rows = [{'team': t['side'], 'name': p['name'], 'kills': 0, 'deaths': 0, 'assists': 0}
            for t in teams for p in t['players']]
    rows[1]['name'] = 'E\u0301va'
    rows[0].update(accountId=100, ownedItems=[100,999])
    rows[4].update(accountId=200, ownedItems=[200])
    snapshot = {'gameClock':'00:30','sampledAt':30000,'teams':teams,'selected':{'player':'Twin','side':2}}
    economy = {'100':{'category':'weapon','cost':800},'200':{'category':'spirit','cost':1600}}
    output = fill_kda(snapshot, [{'gameSeconds':29,'players':rows}], item_economy=economy)
    assert output['selected']['_accountId'] == 100
    assert output['selected']['estimatedInvestmentLowerBound'] == {'weapon':800}
    assert 'estimatedInvestment' not in output['selected']
    assert output['teams'][1]['players'][0]['estimatedInvestment'] == {'weapon':0,'vitality':0,'spirit':1600}


def test_selected_private_id_is_not_exposed_in_public_telemetry():
    from observer_assist.hero_stats import public_telemetry
    raw = {'selected':{'player':'Twin', 'side':3, 'heroId':27, '_accountId':999},'teams':[
        {'side':3,'players':[{'name':'Twin','heroId':27,'_accountId':999}]}]}
    public = public_telemetry(raw)
    assert public['selected'] == {'player':'Twin','side':3,'heroId':27}
    assert public['teams'][0]['players'][0] == {'name':'Twin','heroId':27}
    assert raw['selected']['_accountId'] == 999


def test_live_item_catalog_refreshes_when_atlas_is_built_midmatch(tmp_path, monkeypatch):
    import json
    import observer_assist.hud_kda as module
    from observer_assist.hud_kda import BroadcastKda
    from types import SimpleNamespace
    monkeypatch.setattr(module, 'icon_root', lambda: tmp_path)
    clock = [100]
    monkeypatch.setattr(module, 'monotonic', lambda: clock[0])
    worker = SimpleNamespace(_item_catalog_check=0, _item_catalog_stamp=None)
    refresh = lambda **kwargs: BroadcastKda._refresh_item_catalog(worker, **kwargs)
    refresh(force=True)
    assert 1234567 not in worker._item_names
    (tmp_path / 'catalog.json').write_text(json.dumps({
        'items':[1234567], 'abilityNames':{'new confirmed item':1234567},
        'itemEconomy':{'1234567':{'cost':900,'category':'weapon'}}}))
    refresh()
    assert 1234567 not in worker._item_names
    clock[0] = 101.5
    refresh()
    assert worker._item_names[1234567] == 'New confirmed item'
    assert worker._item_economy['1234567']['cost'] == 900


def test_confirmed_replay_net_worth_backfills_missing_native_total_souls():
    teams = [{'side': side, 'players': [{'name': f'{side}-{i}'} for i in range(4)]} for side in (2, 3)]
    teams[0]['players'][0]['souls'] = '—'
    teams[0]['players'][1]['souls'] = '12.5k'
    teams[0]['players'][2]['souls'] = None
    native = {'gameClock': '18:30', 'teams': teams, 'selected': {'player': '2-0', 'side': 2}}
    players = [{'team': team['side'], 'name': player['name'], 'kills': 0, 'deaths': 0, 'assists': 0}
               for team in teams for player in team['players']]
    players[0]['netWorth'] = 15150
    players[1]['netWorth'] = 12000
    players[2]['netWorth'] = 0
    players[3]['netWorth'] = -1
    assert fill_kda(native, [{'gameSeconds': 1110, 'players': players}])['teams'][0]['players'][1]['souls'] == '12.5k'
    native['matchId'] = '123'
    patched = fill_kda(native, [{'matchId':'123', 'gameSeconds': 1110, 'players': players}])
    assert [p.get('souls') for p in patched['teams'][0]['players']] == [15150, 12000, 0, None]
    assert 'insecureSouls' not in patched['selected']
    assert fill_kda(native, [{'gameSeconds': 1111, 'players': players}]) is native


def test_relay_event_carries_precise_occurrence_clock_despite_wall_timestamp_jitter():
    teams = [{'side': side, 'players': [{'name': f'{side}-{i}'} for i in range(4)]} for side in (2,3)]
    players = [{'team': t['side'], 'name': p['name'], 'kills': 0, 'deaths': 0, 'assists': 0}
               for t in teams for p in t['players']]
    events = [{'id':'m:kill:100:0','kind':'kill','gameSeconds':309.25,
               'killer':{'team':2,'name':'2-0'},'victim':{'team':3,'name':'3-0'}}]
    relay = {'gameSeconds': 309.75, 'players':players, 'events':events}
    native = {'teams':teams,'gameClock':'05:10','sampledAt':100000}
    first, second = (fill_kda(frame,[relay])['events'][0]
                     for frame in (native, {**native,'sampledAt':100800}))
    assert first['at'] != second['at']
    assert first['id'] == second['id'] == events[0]['id']
    assert first['gameSeconds'] == second['gameSeconds'] == 309.25


def test_native_kills_get_only_unambiguous_source_assists_and_unmatched_relay_is_not_suppressed():
    teams = [{'side': side, 'players': [{'name': f'{side}-{i}', 'heroId': side*10+i} for i in range(4)]}
             for side in (2, 3)]
    players = [{'team': t['side'], 'name': p['name'], 'kills': 0, 'deaths': 0, 'assists': 0}
               for t in teams for p in t['players']]
    native = {'id': 'native:1', 'kind': 'kill', 'at': 99900, 'gameClock': '05:10',
              'actor': '2-0', 'actorSide': 2, 'target': '3-0', 'targetSide': 3}
    objective = {'id': 'urn:1', 'kind': 'urnPickup', 'at': 99800}
    observed = {'id': 'relay:1', 'kind': 'kill', 'gameSeconds': 309.25,
                'killer': {'team': 2, 'name': '2-0', 'heroId': 20},
                'victim': {'team': 3, 'name': '3-0', 'heroId': 30},
                'assists': [{'team': 2, 'name': '2-1', 'heroId': 21},
                            {'team': 2, 'name': '2-1', 'heroId': 21},
                            {'team': 2, 'name': '2-0', 'heroId': 20}],
                'souls': 325}
    distinct = {**observed, 'id':'relay:2', 'victim': {'team':3,'name':'3-1','heroId':31},
                'assists': [], 'souls': 800}
    snapshot = {'teams':teams, 'gameClock':'05:10','sampledAt':100000,'events':[native,objective]}
    source = {'players':players,'gameSeconds':309.75,'events':[observed,distinct]}
    final = fill_kda(snapshot, [source])
    assert [row['id'] for row in final['events']] == ['native:1','urn:1','relay:2']
    enriched = final['events'][0]
    assert enriched['at'] == native['at'] and enriched['souls'] == 325
    assert enriched['assists'] == [{'side':2,'name':'2-1','heroId':21}]
    assert enriched['actorHeroId'] == 20 and enriched['targetHeroId'] == 30
    # Native reward is authoritative if already present.
    snapshot['events'][0]['souls'] = 500
    assert fill_kda(snapshot, [source])['events'][0]['souls'] == 500


def test_relay_first_native_later_keeps_first_feed_identity_and_detail():
    teams = [{'side': side, 'players': [{'name': f'{side}-{i}'} for i in range(4)]} for side in (2,3)]
    players = [{'team': t['side'], 'name': p['name'], 'kills': 0, 'deaths': 0, 'assists': 0}
               for t in teams for p in t['players']]
    relay = {'id':'relay:1','kind':'kill','gameSeconds':309.25,
             'killer':{'team':2,'name':'2-0','heroId':11},'victim':{'team':3,'name':'3-0','heroId':12},
             'assists':[{'team':2,'name':'2-1','heroId':13}],'souls':400}
    source = {'gameSeconds':309.75,'players':players,'events':[relay]}
    snapshot = {'teams':teams,'gameClock':'05:10','sampledAt':100000}
    memory = {}
    first = fill_kda(snapshot,[source],feed_memory=memory)['events'][0]
    native = {'id':'native:5','kind':'kill','at':100100,'gameClock':'05:10','actor':'2-0',
              'actorSide':2,'target':'3-0','targetSide':3}
    updated = {**snapshot,'events':[native],'sampledAt':100500}
    enriched = fill_kda(updated,[source],feed_memory=memory)['events']
    assert len(enriched) == 1 and enriched[0]['id'] == first['id'] and enriched[0]['at'] == first['at']
    assert enriched[0]['souls'] == 400
    # The already verified details must not disappear on a temporary relay gap.
    cached = fill_kda(updated,[],feed_memory=memory)['events'][0]
    assert cached['id'] == first['id'] and cached['assists'] == first['assists']


def test_confirmed_relay_only_kill_keeps_its_original_expiry_through_short_packet_gap():
    teams = [{'side':side, 'players':[{'name':f'{side}-{i}'} for i in range(4)]} for side in (2,3)]
    players = [{'team':t['side'],'name':p['name'],'kills':0,'deaths':0,'assists':0}
               for t in teams for p in t['players']]
    event = {'id':'relay:1','kind':'kill','gameSeconds':309.25,
             'killer':{'team':2,'name':'2-0'},'victim':{'team':3,'name':'3-0'}}
    source = {'players':players,'gameSeconds':309.75,'events':[event]}
    memory = {}
    snapshot = {'teams':teams,'gameClock':'05:10','sampledAt':100000}
    first = fill_kda(snapshot,[source],feed_memory=memory)['events'][0]
    held = fill_kda({**snapshot,'sampledAt':101000},[],feed_memory=memory)
    assert held['events'] == [first]
    expired = fill_kda({**snapshot,'sampledAt':113000,'gameClock':'05:23'},[],feed_memory=memory)
    assert expired.get('events',[]) == []


def test_measured_world_values_require_fresh_compatible_relay_and_native_boss_availability():
    teams = [{'side': side, 'players': [{'name': f'{side}-{i}'} for i in range(6)]} for side in (2, 3)]
    rows = [dict(team=team['side'], name=p['name'], kills=0, deaths=0, assists=0)
            for team in teams for p in team['players']]
    rows[0]['bridgeBuffs'] = [{'kind': 'movement', 'secondsRemaining': 21}, {'kind': 'gun', 'secondsRemaining': 1}]
    source = {'gameSeconds': 230, 'players': rows, 'midBossHealth': {'current': 216, 'maximum': 13000}}
    rows[0].update(midBossHitAt=229.5, heroId=42, accountId=123)
    state = {'teams': teams, 'gameClock': '3:51', 'midBossAvailable': True, 'selection':8,
             'selected': {'player':'2-0','side':2,'heroId':42,'accountId':123}, 'sampledAt':100000}
    live = fill_kda(state, [source])
    assert live['midBossHealth'] == source['midBossHealth']
    assert live['midBossEngagement'] == {'player':'2-0','side':2,'expiresAt':101500,'selection':8,'heroId':42}
    for change in ({'selected':{}}, {'selected':{'player':'2-1'}}, {'paused':True}, {'frameHeld':True}, {'cameraSwitching':True}, {'matchId':'other'},
                   {'selected':{'player':'2-0','heroId':91}}, {'selected':{'player':'2-0','side':3}},
                   {'selected':{'player':'2-1','accountId':123}}, {'gameClock':'3:53'}):
        other = fill_kda({**state,**change}, [source])
        assert 'midBossEngagement' not in other and 'midBossHealth' not in other
    assert 'midBossEngagement' not in fill_kda(state, [{**source,'_receivedMs':96999}])
    assert 'midBossEngagement' not in fill_kda(state, [{**source,'gameSeconds':228}])
    assert live['teams'][0]['players'][0]['bridgeBuffs'] == [{'kind': 'movement', 'secondsRemaining': 20}]
    assert 'midBossHealth' not in fill_kda({**state, 'midBossAvailable': False}, [source])
    for change in ({'gameClock': '3:53'}, {'matchEnded': True}, {'teams': teams[:1]}):
        result = fill_kda({**state, **change}, [source])
        assert 'midBossHealth' not in result
        assert 'bridgeBuffs' not in result['teams'][0]['players'][0]


def test_patron_health_requires_fresh_relay_and_never_overrides_native_stage_or_destroyed_base():
    teams = [{'side': side, 'players': [{'name': f'{side}-{i}'} for i in range(6)], 'structures':{'base':True}} for side in (2,3)]
    players = [dict(team=t['side'],name=p['name'],kills=0,deaths=0,assists=0) for t in teams for p in t['players']]
    source = {'gameSeconds':230,'players':players,'patronHealth':{
        '2':{'current':6500,'maximum':10000,'phase':0},
        '3':{'current':2400,'maximum':8000,'phase':1},
    }}
    state = {'teams':teams,'gameClock':'3:51'}
    assert fill_kda(state,[source])['patronHealth']=={'3':source['patronHealth']['3']}
    state['patronHealth']={'2':{'phase':0,'percent':65},'3':{'phase':1,'percent':30}}
    assert fill_kda(state,[source])['patronHealth']==source['patronHealth']
    native = {'2':{'phase':1,'percent':20},'3':{'phase':2,'unavailable':True}}
    assert fill_kda({**state,'patronHealth':native},[source])['patronHealth']==native
    native = {'2':{'phase':0,'percent':10}}
    result = fill_kda({**state,'patronHealth':native},[source])['patronHealth']
    assert result['2']==native['2'] and result['3']==source['patronHealth']['3']
    for change in ({'gameClock':'3:53'},{'matchEnded':True},{'teams':teams[:1]}):
        assert fill_kda({**state,**change},[source]).get('patronHealth')==state['patronHealth']
    destroyed = [{**team,'structures':{'base':False}} for team in teams]
    assert 'patronHealth' not in fill_kda({'teams':destroyed,'gameClock':'3:51'},[source])


def test_patron_engagement_requires_selected_opponent_and_same_live_target_phase():
    teams = [{'side':side,'players':[{'name':f'{side}-{i}'} for i in range(6)]} for side in (2,3)]
    rows = [dict(team=t['side'],name=p['name'],kills=0,deaths=0,assists=0) for t in teams for p in t['players']]
    rows[0].update(heroId=17, patronHit={'seconds':229.5, 'targetSide':3, 'phase':1})
    source = {'gameSeconds':230,'players':rows,'matchId':'1','patronHealth':{'3':{'phase':1,'current':480,'maximum':600}}}
    state = {'teams':teams, 'gameClock':'3:51', 'sampledAt':100000, 'selection':5, 'matchId':'1',
             'selected':{'player':'2-0','heroId':17}}
    assert fill_kda(state,[source])['patronEngagement'] == {
        'player':'2-0','side':2,'heroId':17,'selection':5,'expiresAt':101500,'targetSide':3,'phase':1}
    for change in ({'selected':{'player':'2-1'}}, {'paused':True}, {'frameHeld':True}, {'cameraSwitching':True},
                   {'matchEnded':True}, {'gameClock':'3:53'}, {'matchId':'2'},
                   {'patronHealth':{'3':{'phase':2,'unavailable':True}}},
                   {'teams':[teams[0],{**teams[1],'structures':{'base':False}}]}):
        assert 'patronEngagement' not in fill_kda({**state,**change},[source])
    rows[0]['patronHit']['phase'] = 0
    assert 'patronEngagement' not in fill_kda(state,[source])
    source['patronHealth']['3']['phase'] = 0
    first_phase = fill_kda(state, [source])
    assert first_phase['patronEngagement']['phase'] == 0
    assert first_phase['patronHealth']['3'] == source['patronHealth']['3']
    rows[0]['patronHit']['targetSide'] = 2
    assert 'patronEngagement' not in fill_kda(state,[source])


def test_recorded_boss_hits_survive_missing_unrelated_roster_stats_and_minimap_marker():
    # Selected event fields from public SourceTV match 108575009 at ticks
    # 121126 and 178396. Panorama may have only loaded a subset of its cards.
    name = 'IlluminatiHottie☁'
    teams = [{'side':2,'players':[{'name':name,'heroId':52}]},{'side':3,'players':[{'name':'Taffyko'}]}]
    state = {'teams':teams, 'matchId':'108575009','selection':7,'selected':{'player':name},
             'sampledAt':100000, 'gameClock':'30:18'}
    row = {'name':name, 'team':2, 'heroId':52, 'midBossHitAt':1817.515625}
    source = {'gameSeconds':1817.515625,'matchId':'108575009','players':[row,{'team':3,'name':'Taffyko'}],
              'midBossHealth':{'current':13000,'maximum':13000}}
    combat = fill_kda(state,[source])
    assert combat['midBossAvailable'] is True and combat['midBossHealth'] == source['midBossHealth']
    assert combat['midBossEngagement']['heroId'] == combat['selected']['heroId'] == 52
    assert combat['teams'] == teams
    assert 'midBossEngagement' not in fill_kda({**state,'midBossTimer':'1:23'},[source])
    assert 'midBossEngagement' not in fill_kda(state,[{**source,'matchId':'2'}])
    assert 'midBossEngagement' not in fill_kda(state,[{**source,'players':source['players']+[dict(row,team=3)]}])
    state['gameClock'] = '45:13'
    source.update(gameSeconds=2712.359375,patronHealth={'3':{'phase':0,'current':18500,'maximum':18500}})
    row['patronHit'] = {'seconds':2712.359375,'targetSide':3,'phase':0}
    assert fill_kda(state,[source])['patronEngagement']['targetSide'] == 3
    assert 'patronEngagement' not in fill_kda({**state,'selected':{'player':'Taffyko'}},[source])


def test_buffered_relay_uses_the_native_playback_clock_for_objective_expiry(monkeypatch):
    from observer_assist.hud_kda import BroadcastKda
    worker = BroadcastKda()
    worker.source = '108575009'
    worker._retry_at = float('inf')
    monkeypatch.setattr(worker, '_refresh_item_catalog', lambda: None)
    worker.history.append({'gameSeconds':1817.515625,'matchId':'108575009','_receivedMs':50000,
        'players':[{'name':'IlluminatiHottie☁','heroId':52,'team':2,'midBossHitAt':1817.515625}],
        'midBossHealth':{'current':13000,'maximum':13000}})
    state = {'teams':[{'side':2,'players':[{'name':'IlluminatiHottie☁'}]}], 'matchId':'108575009',
             'selected':{'player':'IlluminatiHottie☁'},'gameClock':'30:18', 'sampledAt':100000}
    shown = worker.update(worker.source, state)
    assert shown['midBossEngagement']['expiresAt'] <= 103000
    assert 'midBossEngagement' not in worker.update(worker.source,{**state,'sampledAt':104000})


def test_selected_card_native_truncated_label_requires_unique_signature_hero_and_exact_projection():
    from observer_assist.hud_kda import canonical_selected
    abilities = {'assassinate': 3}
    hero_names = {'vindicta': 3}
    snapshot = {'selected':{'player':'awed>', 'hp':1191, 'maxHp':2493,
                            'abilitySlots':[{'name':'ASSASSINATE'}]},
                'teams':[{'side':2,'players':[{'name':'awed><','hero':'VINDICTA','souls':'30k'}]}]}
    assert canonical_selected(snapshot, abilities, hero_names)['selected']['player'] == 'awed><'
    assert canonical_selected(snapshot, {}, hero_names) is snapshot
    snapshot['teams'][0]['players'].append({'name':'awed>','hero':'OTHER'})
    assert canonical_selected(snapshot, abilities, hero_names) is snapshot
    snapshot['teams'][0]['players'] = [{'name':'awed><more','hero':'VINDICTA'}]
    assert canonical_selected(snapshot, abilities, hero_names) is snapshot


def test_partial_roster_card_uses_only_exact_same_match_player_and_keeps_native_hp():
    snap = {'matchId':'100', 'gameClock':'27:58', 'selected':{'player':'awed><','side':2,'hp':1191,'maxHp':2493},
            'teams':[{'side':2,'players':[{'name':'awed><','hero':'VINDICTA'}]}]}
    source = {'gameSeconds':1677,'matchId':'100','players':[{'team':2,'name':'awed><','heroId':3,
              'netWorth':30000,'health':1180,'maxHealth':2493,'ownedItems':[100,101]}]}
    result = fill_kda(snap,[source])
    assert result['selected']['ownedItemIds'] == [100,101]
    assert result['selected']['hp'] == 1191
    assert result['teams'][0]['players'][0]['souls'] == 30000
    assert 'kills' not in result['teams'][0]['players'][0]
    no_hp = {**snap,'selected':{'player':'awed><','side':2}}
    fresh = fill_kda(no_hp,[source])['selected']
    assert (fresh['hp'], fresh['maxHp']) == (1180, 2493)
    assert 'hp' not in fill_kda(no_hp,[{**source,'gameSeconds':1674}])['selected']
    assert fill_kda(snap,[{**source,'matchId':'99'}]) is snap
    for conflict in ({'side':3}, {'heroId':44}, {'_accountId':42}):
        other = {**snap,'selected':{**snap['selected'],**conflict}}
        assert fill_kda(other,[source]) is other
    snap['teams'][0]['players'][0]['heroId'] = 13
    assert fill_kda(snap,[source]) is snap


def test_objective_hit_window_is_identical_for_full_and_partial_sourcetv_segments():
    # Match 108575009. Tick 121126: Mid Boss hit the selected pawn.
    # Tick 178396: the same pawn damaged the opposing phase-0 Patron.
    name = 'IlluminatiHottie☁'
    teams = [{'side':side, 'players':[{'name':f'{side}-{i}'} for i in range(6)]} for side in (2,3)]
    teams[0]['players'][0]['name'] = name
    roster = [dict(team=t['side'],name=p['name'],kills=0,deaths=0,assists=0) for t in teams for p in t['players']]
    state = {'teams':teams, 'selected':{'player':name}, 'matchId':'108575009', 'sampledAt':100000}
    for clock, expired, second, fields, world, key in (
        ('30:20','30:21',1817.515625,{'midBossHitAt':1817.515625},
         {'midBossHealth':{'current':13000,'maximum':13000}},'midBossEngagement'),
        ('45:15','45:16',2712.359375,{'patronHit':{'seconds':2712.359375,'targetSide':3,'phase':0}},
         {'patronHealth':{'3':{'current':18500,'maximum':18500,'phase':0}}},'patronEngagement')):
        for active_teams in (teams, [{**t,'players':t['players'][:2]} for t in teams]):
            rows = [{**roster[0], **fields,'heroId':52}, *roster[1:]]
            source = {'gameSeconds':second,'players':rows,'matchId':'108575009', **world}
            native = {**state,'teams':active_teams,'gameClock':clock}
            marker = fill_kda(native,[source])[key]
            assert marker['player'] == name and marker['expiresAt'] == 100000 + round(1000 * (second % 1))
            assert key not in fill_kda({**native,'gameClock':expired},[source])
            assert key not in fill_kda({**native,'matchEnded':True},[source])


def test_shipped_signature_catalog_recognizes_live_heroes_without_installed_atlas(tmp_path, monkeypatch):
    import observer_assist.hud_kda as module
    monkeypatch.setattr(module, 'icon_root', lambda:tmp_path)
    _, _, abilities, heroes = module._item_catalog()
    for hero, spell in [('VINDICTA','ASSASSINATE'), ('VISCOUS','PUDDLE PUNCH')]:
        snapshot = {'selected':{'player':'awed>','abilitySlots':[{'name':spell}]},
                    'teams':[{'side':3,'players':[{'name':'awed><','hero':hero}]}]}
        result = module.canonical_selected(snapshot, abilities, heroes)
        assert result['selected']['player'] == 'awed><'
        assert 'heroId' not in result['selected']


def test_objective_status_distinguishes_clock_identity_and_confirmed_hit_without_disclosing_relay_details():
    from observer_assist.hud_kda import objective_status
    native = {'gameClock':'30:19','matchId':'108575009','selected':{'player':'A','side':2,'heroId':52}}
    row = {'gameSeconds':1817.515625,'matchId':'108575009','players':[
        {'team':2,'name':'A','heroId':52,'accountId':42,'midBossHitAt':1817.515625}]}
    status = objective_status(native,[row],True)
    assert status['alignedRelaySeconds'] == 1817.515625 and status['ageSeconds'] == 1.484375
    assert status['selectedMidBossHitSeconds'] == 1817.515625
    assert status['reason'] == 'hit-not-presented' and 'account' not in str(status)
    assert objective_status({**native,'midBossEngagement':{'player':'A'}},[row],True)['reason'] == 'engaged'
    assert objective_status({**native,'gameClock':'30:25'},[row],True)['reason'] == 'relay-behind'
    assert objective_status({**native,'selected':{'player':'B'}},[row],True)['reason'] == 'selected-not-matched'
    assert objective_status(native,[{**row,'matchId':'123'}],True)['reason'] == 'different-match'
    assert objective_status(native,[],True)['reason'] == 'waiting-for-relay'


def test_clipped_name_proof_survives_same_selection_signature_gap_only():
    from observer_assist.hud_kda import canonical_selected
    memory = {}
    snapshot = {'matchId':'1', 'selection':1, 'selected':{'player':'awed>', 'abilitySlots':[{'name':'ASSASSINATE'}]},
                'teams':[{'side':2,'players':[{'name':'awed><','hero':'VINDICTA'}]}]}
    def resolve():
        return canonical_selected(snapshot, {'assassinate':3}, {'vindicta':3}, memory)['selected']['player']
    assert resolve() == 'awed><'
    snapshot['selected'].pop('abilitySlots')
    assert resolve() == 'awed><'
    snapshot['selection'] = 2
    assert resolve() == 'awed>'


def test_selected_rolling_damage_15_seconds_and_dps_are_measured_not_match_total():
    from observer_assist.hud_kda import fill_kda
    def source(sec,damage,match='123',account=42):
        return {'matchId':match,'gameSeconds':sec,'players':[{'name':'A','team':2,'accountId':account,
                    'heroId':12,'heroDamage':damage}]}
    frame={'matchId':'123','gameClock':'10:00','sampledAt':100000,'selected':{'player':'A','side':2},
           'teams':[{'side':2,'players':[{'name':'A','heroId':12,'_accountId':42}]},{'side':3,'players':[]}]}
    history=[source(585,12000),source(597,13400),source(600,14000)]
    reading=fill_kda(frame,history)['selected']['damageReading']
    assert reading == {'gameSeconds':600,'source':'sourcetv','damage15':2000,'windowSeconds':15,'dps':200}
    assert fill_kda({**frame,'gameClock':'10:04'},history)['selected']['damageReading']['lagSeconds']==4
    assert 'damageReading' not in fill_kda({**frame,'gameClock':'10:08'},history)['selected']
    assert 'damageReading' not in fill_kda(frame,[source(585,12000,'122'),source(597,13400,'122'),history[-1]])['selected']
    assert 'damageReading' not in fill_kda(frame,[source(585,12000,account=43),source(597,13400,account=43),history[-1]])['selected']
    partial=fill_kda(frame,history[-2:])['selected']['damageReading']
    assert partial['dps']==200 and 'damage15' not in partial
    native={**frame,'selected':{**frame['selected'],'damageReading':{'source':'panorama','damage15':17,'dps':2,'gameSeconds':600}}}
    assert fill_kda(native,history)['selected']['damageReading']==native['selected']['damageReading']


def test_relay_hits_are_never_shown_even_if_fresh_and_identity_matches():
    from observer_assist.hud_kda import fill_kda
    p={'name':'A','team':2,'accountId':42,'heroId':12,'heroDamage':800,
        'heroDamageHits':[{'id':1,'gameSeconds':599.5,'amount':42,'critical':True},{'id':2,'gameSeconds':590,'amount':80}]}
    s={'matchId':'123','gameSeconds':600,'players':[p]}
    f={'matchId':'123','gameClock':'10:00','sampledAt':100000,'selected':{'player':'A','side':2},
       'teams':[{'side':2,'players':[{'name':'A','heroId':12,'_accountId':42}]},{'side':3,'players':[]}]}
    assert 'damageReading' not in fill_kda(f,[s])['selected']
    native = {'source':'panorama','gameSeconds':600,'hits':[dict(p['heroDamageHits'][0], amount=85)]}
    f_native = {**f, 'selected':{**f['selected'], 'damageReading':native}}
    assert fill_kda(f_native,[s])['selected']['damageReading'] == native
    assert 'damageReading' not in fill_kda({**f,'gameClock':'10:04'},[s])['selected']
    assert 'damageReading' not in fill_kda({**f,'matchId':'124'},[s])['selected']


def test_damage_meter_uses_relay_game_clock_even_when_relay_is_ahead_in_wall_time():
    from observer_assist.hud_kda import fill_kda
    def row(sec, damage):
        return {'matchId':'123','gameSeconds':sec,'_receivedMs':72000,'players':[
            {'name':'A','team':2,'accountId':42,'heroId':12,'heroDamage':damage}]}
    frame={'matchId':'123','gameClock':'10:00','sampledAt':100000,
           'selected':{'player':'A','side':2},
           'teams':[{'side':2,'players':[{'name':'A','heroId':12,'_accountId':42}]},{'side':3,'players':[]}]}
    aligned=row(599.5,14000)
    aligned['players'][0]['heroDamageHits']=[{'id':17,'gameSeconds':599.2,'amount':123}]
    history=[row(584.5,12000),row(596.5,13400),aligned,row(628,20000)]
    selected=fill_kda(frame,history)['selected']
    assert selected['damageReading']['damage15']==2000
    assert selected['damageReading']['dps']==200
    assert 'hits' not in selected['damageReading']  # late hits no longer flash after the actual shot
    assert fill_kda({**frame,'matchId':'124'},history)['selected'].get('damageReading') is None


def test_same_match_rejoin_cannot_resurrect_destroyed_lane_towers():
    from observer_assist.hud_kda import StructureMemory
    memory=StructureMemory()
    def frame(match,clock,alive):
        return {'matchId':match,'gameClock':clock,'teams':[
            {'side':2,'structures':{'guardians':[alive,True,True],'walkers':[alive,True,None],'titan':alive}},
            {'side':3,'structures':{'guardians':[True,True,True]}}]}
    memory.project(frame('123','24:00',False))
    assert memory.project(None) is None
    result=memory.project(frame('123','25:00',True))['teams'][0]['structures']
    assert result['guardians']==[False,True,True]
    assert result['walkers']==[False,True,None]
    assert result['titan'] is True
    assert memory.project(frame('123','10:00',True))['teams'][0]['structures']['guardians'][0] is True
    assert memory.project(frame('124','04:00',True))['teams'][0]['structures']['guardians'][0] is True


def test_relay_hit_with_exact_subsecond_alignment_does_not_reach_hud():
    from observer_assist.hud_kda import fill_kda
    hit = {'id':3,'gameSeconds':600.25,'amount':85}
    source = {'matchId':'123','gameSeconds':600.3,'players':[
        {'name':'A','team':2,'heroId':12,'accountId':42,'heroDamage':1200,'heroDamageHits':[hit]}]}
    frame = {'matchId':'123','gameClock':'10:00','sampledAt':100350,
             'selected':{'player':'A','side':2},
             'teams':[{'side':2,'players':[{'name':'A','heroId':12,'_accountId':42}]},{'side':3,'players':[]}]}
    assert 'damageReading' not in fill_kda(frame,[source],clock_anchor_ms=100200)['selected']
    latest=fill_kda(frame,[source],clock_anchor_ms=100000)
    assert 'damageReading' not in latest['selected']
    assert latest['teams'][0]['players'][0]['heroDamage'] == 1200
    assert 'damageReading' not in fill_kda({**frame,'paused':True},[source],clock_anchor_ms=100000)['selected']


def test_selected_structure_uses_exact_handle_and_rejects_other_camera_or_stale_relay():
    teams=[{'side':side,'players':[{'name':f'{side}-{i}'} for i in range(6)]} for side in (2,3)]
    rows=[dict(team=t['side'],name=p['name'],kills=0,deaths=0,assists=0) for t in teams for p in t['players']]
    rows[0].update(heroId=17,structureHit={'kind':'guardian','targetSide':3,'target':123,
                                          'seconds':229.5,'current':480,'maximum':600})
    source={'gameSeconds':230,'players':rows,'matchId':'1'}
    state={'teams':teams,'gameClock':'3:51','sampledAt':100000,'selection':5,'matchId':'1',
           'selected':{'player':'2-0','heroId':17},'objectiveFrame':True,'objectiveBars':[]}
    actual=fill_kda(state,[source])
    assert actual['structureEngagement']['target']==123
    assert actual['structureHealth']=={'kind':'guardian','side':3,'target':123,'current':480,'maximum':600}
    for change in ({'selected':{'player':'2-1'}},{'cameraSwitching':True},{'paused':True},
                   {'gameClock':'3:54'},{'matchId':'2'},{'matchEnded':True}):
        assert 'structureEngagement' not in fill_kda({**state,**change},[source])

def test_partial_delayed_relay_fills_only_missing_cumulative_data_for_exact_match():
    native = {'matchId':'151268430','gameClock':'13:22','teams':[
        {'side':2,'players':[{'name':'Alice','kills':2,'deaths':0,'assists':None,'heroHealing':17},
                             {'name':'Bob','kills':0,'deaths':0,'assists':0}]}]}
    relay = {'matchId':'151268430','gameSeconds':780,'players':[
        {'team':2,'name':'Alice','kills':4,'deaths':2,'assists':5,'heroDamage':1000,'heroHealing':80,'objectiveDamage':24}]}
    result=fill_kda(native,[relay])
    first,second=result['teams'][0]['players']
    assert (first['kills'],first['deaths'],first['assists'])==(2,0,5)
    assert (first['heroDamage'],first['heroHealing'],first['objectiveDamage'])==(1000,17,24)
    assert first['sourceTvAgeSeconds']==22
    assert second==native['teams'][0]['players'][1]
    assert fill_kda(native,[{**relay,'matchId':'151268431'}]) is native
    assert fill_kda(native,[{**relay,'gameSeconds':803}]) is native


def test_one_missing_player_does_not_hide_other_players_builds_or_reset_kda():
    mid = '151906704'
    native = {'matchId':mid, 'gameClock':'10:44','teams':[
        {'side':side,'players':[{'name':f'{side}-{i}', 'heroId':i+1, 'kills':int(i==0),
                                 'deaths':0,'assists':0} for i in range(6)]} for side in (2,3)]}
    relay = {'matchId':mid,'gameSeconds':643,'players':[
        {'name':p['name'],'team':t['side'],'heroId':p['heroId'],'kills':5,'deaths':2,'assists':8,
         'heroDamage':700,'heroHealing':0,'objectiveDamage':33,'ownedItems':[100]}
        for t in native['teams'] for p in t['players']]}
    relay['players'][-1]['heroId'] = 99
    result = fill_kda(native,[relay])
    players = [p for t in result['teams'] for p in t['players']]
    assert players[0]['kills'] == 1
    assert players[1]['kills'] == 5 and players[1]['assists'] == 8
    assert all(p['heroDamage']==700 and p['ownedItemIds']==[100] and p['heroHealing']==0 for p in players[:-1])
    assert 'heroDamage' not in players[-1] and 'ownedItemIds' not in players[-1]
    result = fill_kda(native,[{**relay,'gameSeconds':630}])
    assert 'ownedItemIds' not in result['teams'][0]['players'][1]


def test_exact_match_relay_recovers_objective_placeholder_without_overwriting_native_damage():
    mid='152367900'
    teams=[{'side':side,'players':[{'name':f'{side}-{i}','heroId':i+1,'kills':1,'deaths':0,
            'assists':1,'objectiveDamage':0} for i in range(6)]} for side in (2,3)]
    teams[0]['players'][0]['objectiveDamage']=800
    native={'matchId':mid,'gameClock':'15:46','teams':teams}
    rows=[{'team':t['side'],'name':p['name'],'heroId':p['heroId'],'kills':1,'deaths':0,'assists':1,
           'objectiveDamage':0 if p['name']=='2-2' else 1947} for t in teams for p in t['players']]
    relay={'matchId':mid,'gameSeconds':945,'players':rows}
    result=fill_kda(native,[relay]); first=result['teams'][0]['players']
    assert [p['objectiveDamage'] for p in first[:3]]==[800,1947,0]
    assert first[1]['statisticsSources']['objectiveDamage']=='sourcetv'
    partial={**relay,'gameSeconds':930,'players':[rows[1]]}
    assert fill_kda(native,[partial])['teams'][0]['players'][1]['objectiveDamage']==1947
    for invalid in ({**relay,'matchId':'152367901'},{**relay,'gameSeconds':947},
                    {**relay,'players':[{**rows[1],'heroId':99}]}):
        assert fill_kda(native,[invalid])['teams'][0]['players'][1]['objectiveDamage']==0


def test_partial_relay_keeps_individual_builds_kills_purchases_and_timers_after_switch():
    from observer_assist.hud_kda import RosterObservations
    obs = RosterObservations()
    names = {11:'First', 12:'Second'}
    economy = {'11':dict(category='weapon',cost=800),'12':dict(category='spirit',cost=1600)}
    frame = {'matchId':'152367900','gameClock':'10:00','sampledAt':100000,'selected':{'player':'2-0','side':2},
             'teams':[{'side':side,'players':[dict(name=f'{side}-{i}', heroId=i+1,
                     ultimate=dict(unlocked=True, ready=False)) for i in range(6)]} for side in (2,3)]}
    players = [dict(team=t['side'], name=p['name'], heroId=p['heroId'], ownedItems=[11],
                    loadout=[dict(id=13,slot=1,level=2)], ultimate=dict(cooldown=65))
               for t in frame['teams'] for p in t['players']]
    kill = dict(kind='kill', id='kill1', gameSeconds=600,
                killer=dict(name='2-0',team=2), victim=dict(name='3-0',team=3))
    players[0]['purchaseHistory'] = [dict(id='sale1',gameSeconds=599,itemId=11)]
    source = {'matchId':frame['matchId'],'players':players,'gameSeconds':600,'events':[kill]}
    merged = fill_kda(frame,[source],names,economy)
    result = obs.project(merged,600,names,{},economy)
    assert result['events'][0]['target']=='3-0'
    from observer_assist.fight_recap import FightRecap
    fights = FightRecap()
    fights.observe(result, frame['matchId'])
    assert fights.state()['recap']['events'][0]['target']['name'] == '3-0'
    assert result['selected']['purchaseHistory'][0]['name']=='First'
    for team in result['teams']:
        for p in team['players']:
            assert p['estimatedInvestment']==dict(weapon=800,vitality=0,spirit=0)
            assert p['loadout'][0]['level']==2 and p['ultimate']['cooldown']==65
    frame['selected']={'player':'3-3','side':3}
    after = obs.project(frame,603,names,{},economy)
    assert all(p['ultimate']['cooldown']==62 for t in after['teams'] for p in t['players'])
    assert 'purchaseHistory' not in after['selected']
    after = obs.project(dict(frame,paused=True),603,names,{},economy)
    assert after['teams'][0]['players'][0]['ultimate']['cooldown']==62
    frame['teams'][1]['players'][1]['ultimate']['ready']=True
    frame['teams'][0]['players'][2]['heroId']=100
    after = obs.project(frame,604,names,{},economy)
    assert 'cooldown' not in after['teams'][1]['players'][1]['ultimate']
    assert 'cooldown' not in after['teams'][0]['players'][2]['ultimate']
    after = obs.project(dict(frame,matchId='152367901'),605,names,{},economy)
    assert all('cooldown' not in p['ultimate'] and 'purchaseHistory' not in p for t in after['teams'] for p in t['players'])


def test_card_inventory_delta_never_replays_first_frame_or_delayed_confirmation():
    from observer_assist.hud_kda import RosterObservations
    obs=RosterObservations()
    def read(clock, keys, **extras):
        row = dict(name='a',cardRanks=[0,1,2,3],cardItems=keys,**extras)
        data = dict(matchId='123',selected=dict(side=2,player='a'),teams=[dict(side=2, players=[row])])
        return obs.project(data,clock,{1:'One',2:'Two'}, {('abilityImages','a'):1,('abilityImages','b'):2},{})
    first=read(6,['a'])
    assert first['teams'][0]['players'][0]['abilitySlots'][-1]=={'index':3,'level':3}
    assert 'purchaseHistory' not in first['selected']
    second=read(7,['a','b'])['selected']['purchaseHistory']
    assert len(second)==1 and second[0]['itemId']==2 and second[0]['source']=='inventory'
    confirmation=[dict(id='proof',gameSeconds=6.9,itemId=2)]
    for clock in (8,9):
        final=read(clock,['a','b'],purchaseHistory=confirmation)['selected']['purchaseHistory']
        assert len(final)==1 and final[0]['id']==second[0]['id'] and final[0]['gameSeconds']==6.9
    assert 'purchaseHistory' not in read(4,['a','b'])['selected']


def test_delayed_builds_timers_and_recap_stay_on_the_matching_map():
    from observer_assist.hud_kda import RosterObservations
    obs=RosterObservations()
    frame=dict(matchId='123',gameClock='02:00',teams=[
        dict(side=s,players=[dict(name=f'{s}-{i}',heroId=10*s+i,
             ultimate=dict(unlocked=True,ready=False)) for i in range(6)]) for s in (2,3)])
    kill=dict(kind='kill',id='123:kill:12',gameSeconds=85)
    source=dict(matchId='123',gameSeconds=86,events=[kill,dict(kill,id='124:kill:12')],
        players=[dict(team=t['side'],heroId=p['heroId'],accountId=100+p['heroId'],name=p['name'],
                 ownedItems=[1234],ultimate=dict(cooldown=90)) for t in frame['teams'] for p in t['players']])
    def read(clock, relay=True):
        frame['gameClock']=f'{clock//60}:{clock%60:02}'
        return obs.project(fill_kda(frame,[source] if relay else []),clock,{}, {}, {})
    value=read(120)
    assert not value.get('events') and value['_fightSource']['events']==[kill]
    players=[p for t in value['teams'] for p in t['players']]
    assert len(players)==12 and all(p['ultimate']['cooldown']==56 and p.get('_accountId')==100+p['heroId']
        and p['lastSeenInventory']==dict(gameSeconds=86,ids=[1234]) and 'ownedItemIds' not in p for p in players)
    frame['selected']=dict(side=2,player='2-0',abilitySlots=[dict(key='4',name='Fourth',cooldown=31)])
    assert read(121)['teams'][0]['players'][0]['ultimate']['cooldown']==31
    frame['selected']=dict(side=2,player='2-1')
    assert read(122)['teams'][0]['players'][0]['ultimate']['cooldown']==30
    frame['teams'][0]['players'][0]['ultimate']['ready']=True
    assert 'cooldown' not in read(123)['teams'][0]['players'][0]['ultimate']
    frame['teams'][0]['players'][0]['ultimate']['ready']=False
    assert 'cooldown' not in read(124)['teams'][0]['players'][0]['ultimate']
    frame['matchId']='124'
    other=read(125)
    assert '_fightSource' not in other
    assert all('cooldown' not in p['ultimate'] and 'lastSeenInventory' not in p
               for t in other['teams'] for p in t['players'])


def test_native_death_deduplicates_late_kill_and_ignores_short_revive():
    from observer_assist.hud_kda import NativeDeaths
    obs=NativeDeaths()
    def read(clock,respawn,events=(),mid='20'):
        return obs.project(dict(matchId=mid,sampledAt=clock*1000,events=list(events),
            teams=[dict(side=3,players=[dict(name='Guest',hpPercent=0 if respawn else 95,
                                             respawn=str(respawn))])]),clock)['events']
    assert read(1,0)==read(2,3)==read(3,0)==[]
    death,=read(4,70)
    assert death['target']=='Guest' and 'actor' not in death
    real=dict(kind='kill',target='Guest',targetSide=3,actor='Actual',at=4500)
    assert read(5,69,[real])==[real]
    assert not read(6,68)
    assert not read(7,0) and not read(8,50,mid='21')


def test_first_item_on_empty_selected_slots_then_camera_change_and_restore():
    from observer_assist.hud_kda import RosterObservations
    obs=RosterObservations()
    def read(clock,selected):
        frame=dict(matchId='456',teams=[dict(side=2,players=[dict(name='A'),dict(name='B')])],
                   selected=selected)
        return obs.project(frame,clock,{234:'Test'}, {}, {})['teams'][0]['players'][0]
    active=dict(player='A',side=2,itemSlots=[dict(empty=True)],passiveItemSlots=[])
    assert not read(30,active).get('purchaseHistory')
    active['itemSlots']=[dict(itemId=234)]
    bought=read(31,active)
    assert [r['itemId'] for r in bought['purchaseHistory']]==[234]
    saved=read(32,dict(player='B',side=2))
    assert saved['lastSeenInventory']['ids']==[234]
    obs=RosterObservations()
    read(35,{})
    obs.restore(dict(matchId='456',gameClock='0:32',teams=[dict(side=2,players=[saved])]))
    result=read(36,{})
    assert result['lastSeenInventory']['ids']==[234]
    assert result['purchaseHistory']==bought['purchaseHistory']
    assert 'lastSeenInventory' not in read(10,{})


def test_first_blood_uses_single_credited_kill_not_first_row_on_connect():
    from observer_assist.hud_kda import NativeDeaths
    detector=NativeDeaths()
    frame=dict(matchId='81',sampledAt=1000,teams=[
        dict(side=2,kills=1,players=[dict(name='A')]),dict(side=3,kills=0,players=[dict(name='B')])],
        events=[dict(id='first',kind='kill',actorSide=2,actor='A',target='B')])
    assert detector.project(frame,15)['events'][0]['firstBlood']
    frame['teams'][0]['kills']=2
    assert detector.project(frame,16)['events'][0]['firstBlood']
    assert not detector.project({**frame,'matchId':'82'},50)['events'][0].get('firstBlood')


def test_panorama_sweeps_on_both_teams_without_selecting_any_player():
    from observer_assist.hud_kda import RosterObservations
    obs=RosterObservations()
    def read(sec,mid='812',**flags):
        teams=[dict(side=side,players=[
            dict(name=f'{side}.{i}',ultimate=dict(dict(unlocked=True,ready=False,
                sweepDegrees=(300+i-3*sec if side==2 else 60+i+3*sec)), **flags))
            for i in range(6)]) for side in (2,3)]
        data=obs.project(dict(matchId=mid,teams=teams),sec,{}, {}, {})
        return [p['ultimate'] for t in data['teams'] for p in t['players']]
    for sec in range(4):
        assert all('cooldown' not in u for u in read(sec))
    values=read(4)
    assert len(values)==12 and all(u['estimated'] and u['source']=='panoramaSweep' for u in values)
    assert values[0]['cooldown']==values[6]['cooldown']==96
    assert all('estimated' not in u and u['cooldown']==25 for u in read(5,cooldown=25))
    assert all('cooldown' not in u for u in read(6,ready=True))
    assert all('cooldown' not in u for u in read(7))
    assert all('cooldown' not in u for u in read(8,mid='813'))
    for t in range(9,17):
        assert all('cooldown' not in u for u in read(t,mid='813',sweepDegrees=120))


def test_spectator_cut_retains_old_label_without_ability_identity():
    from observer_assist.hud_kda import RosterObservations
    obs = RosterObservations()
    players = [dict(name=name, heroId=i, ultimate=dict(ready=False, unlocked=True))
               for i, name in enumerate(('together', 'balaclava'), 1)]
    def read(sec, who, label, relay=False):
        frame = dict(matchId='153689658', gameClock=f'17:{sec:02}', selection=who,
                     teams=[dict(side=2, players=players)],
                     selected=dict(player=players[who]['name'], side=2, ultimate=dict(cooldown=24),
                                   abilitySlots=[dict(key='4', name=label, cooldown=24)]))
        source = dict(matchId=frame['matchId'], gameSeconds=1020+sec,
                      players=[dict(name='balaclava', team=2, heroId=2, ultimate=dict(cooldown=100))])
        merged = fill_kda(frame,[source] if relay else [], signature_heroes={'traveler':1})
        return obs.project(merged,1020+sec,{}, {}, {})
    assert read(46,0,'Traveler')['selected']['ultimate']['cooldown'] == 24
    cut = read(47,1,None,True)
    assert cut['selected']['ultimate']['source'] == 'sourcetv'
    assert cut['selected']['ultimate']['cooldown'] == 100
    assert cut['selected']['abilitySlots'][0]['cooldown'] is None
    for sec, label in ((48,None),(49,'Traveler'),(50,None)):
        value = read(sec,1,label)
        assert [p['ultimate']['cooldown'] for p in value['teams'][0]['players']] == [70-sec,147-sec]
    players[1]['ultimate']['ready'] = True
    assert 'cooldown' not in read(51,1,None)['selected']['ultimate']


def test_team_patron_health_survives_partial_stats_and_free_camera_with_current_match():
    players = [dict(name='Alpha', team=2, heroId=5, accountId=123),
               dict(name='Beta', team=3, heroId=7, accountId=456)]
    teams = [dict(side=p['team'], players=[dict(name=p['name'], heroId=p['heroId'], _accountId=p['accountId'])])
             for p in players]
    native = {'matchId':'153689658','gameClock':'37:10','teams':teams, 'selected':{}}
    health = {'2':{'phase':0,'current':10250,'maximum':10500},
              '3':{'phase':1,'current':4200,'maximum':10000}}
    relay = {'gameSeconds':2229.5,'matchId':'153689658','players':players,'patronHealth':health}
    assert fill_kda(native,[relay]).get('patronHealth') == health
    for conflict in (dict(accountId=987),dict(heroId=666),dict(name='someone else'),dict(team=3)):
        other = dict(relay,players=[dict(players[0],**conflict),players[1]])
        assert fill_kda(native,[other]).get('patronHealth') == {'3':health['3']}
    damaged = dict(native, patronHealth={'3':{'phase':1,'percent':22,'patron':'king'}})
    result = fill_kda(damaged,[relay])
    assert result['patronHealth']['3']==damaged['patronHealth']['3']
    assert result['patronHealth']['2']==health['2']
    for changes in (dict(gameClock='37:13'),dict(gameClock='37:09'),dict(matchId='11111111'),
                    dict(matchEnded=True),dict(frameHeld=True),dict(matchId=None)):
        assert 'patronHealth' not in fill_kda({**native,**changes},[relay])
