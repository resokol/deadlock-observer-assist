"""Read-only preview of the exact selected export, without changing its schema."""
from dataclasses import dataclass
import json

from .network_export import OverlayHistoryFeed
from .tournament_exports import GRAPHICS_SECTIONS, DEFAULT_GRAPHICS_SECTIONS, graphics_document, graphics_table, tournament_table

PREVIEW_ROWS = 5
PREVIEW_LABELS = {
    'first_blood_player':'First Blood','first_blood_side':'Сторона First Blood','first_blood_seconds':'First Blood, с',
    'points':'Очки','rank':'Место','series_played':'Сыграно серий','build_item_ids':'Сборка','samples':'Замеры',
    'match_id':'Match ID','played_at':'Дата матча','season':'Этап','stage':'Этап',
    'team_name':'Команда','team_names':'Команды','name':'Ник / название',
    'team_id':'ID команды','identity':'ID игрока','account_id':'Steam ID',
    'hero_id':'ID героя','hero_name':'Герой','amber_team':'Amber','sapphire_team':'Sapphire',
    'winner_team':'Победитель','winning_side':'Сторона победителя','duration_seconds':'Длительность, с',
    'matches':'Матчи','played_matches':'Матчи','wins':'Победы','losses':'Поражения',
    'technical_wins':'Тех. побед','technical_losses':'Тех. поражений','series_wins':'Побед в сериях',
    'series_losses':'Поражений в сериях','stage_outcome':'Итог этапа','result_status':'Статус',
    'win_rate':'Винрейт, %','kills':'Убийства','deaths':'Смерти','assists':'Ассисты',
    'souls':'Души','hero_damage':'Урон по героям','objective_damage':'Урон по объектам',
    'healing':'Лечение','avg_dps':'Средний DPS','avg_hero_damage':'Средний урон',
    'avg_healing':'Среднее лечение','picks':'Пики','metric':'Показатель','value':'Значение',
    'players':'Игроки','team_a':'Команда A','team_b':'Команда B','score_a':'Счёт A',
    'score_b':'Счёт B','best_of':'Формат','status':'Статус',
}


@dataclass(frozen=True)
class ExportPreview:
    headers: tuple = ()
    rows: tuple = ()
    total: int = 0
    history: bool = False


def build_export_preview(store, identifier, live_table=None, *, graphics_choices=None, graphics_live=None, graphics_tabular=False):
    if not identifier:
        return ExportPreview()
    if identifier.startswith('graphics-'):
        data=graphics_document(store,identifier,(graphics_choices or {}).get(identifier,DEFAULT_GRAPHICS_SECTIONS),graphics_live)
        if data is None:return ExportPreview()
        if graphics_tabular:
            headers,records=graphics_table(data)
            return ExportPreview(tuple(headers),tuple(map(tuple,records[:PREVIEW_ROWS])),len(records))
        rows=[]
        for key,label in GRAPHICS_SECTIONS.items():
            if key in data:
                section=data[key]
                count=(len((section or {}).get('players',[])) if key=='last_match' else
                       len(section) if isinstance(section,list) else int(section is not None))
                rows.append((label,count))
        return ExportPreview(('Раздел','Записей'),rows,len(rows))
    if identifier.startswith('dsm-overlay-'):
        body=OverlayHistoryFeed(lambda:store)(identifier)
        if not body:
            return ExportPreview(history=True)
        data=json.loads(body)['tournament']
        names={t['id']:t['name'] for t in data['teams']}
        matches=data['matches']
        rows=[]
        for m in matches[:PREVIEW_ROWS]:
            left,right=names.get(m['left'],''),names.get(m['right'],'')
            winner=left if m['winner']==2 else right if m['winner']==3 else ''
            rows.append((m['id'],left,right,winner,m.get('durationSeconds',''),len(m['players'])))
        return ExportPreview(('match_id','amber_team','sapphire_team','winner_team','duration_seconds','players'),
                             tuple(rows),len(matches),True)
    table=live_table if live_table is not None else tournament_table(store,identifier)
    if table is None:
        return ExportPreview()
    headers,rows=table
    visible = rows if identifier in ('live-current','match-live-rates') or identifier.endswith(('-live-players','-final-players')) or identifier.startswith('match-latest-final-players') else rows[:PREVIEW_ROWS]
    return ExportPreview(tuple(headers), tuple(map(tuple, visible)), len(rows))
