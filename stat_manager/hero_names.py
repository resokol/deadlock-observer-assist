"""Deadlock hero IDs from heroes.vdata and EN/RU citadel_gc_hero_names game tokens.
English data revision: SteamDatabase/GameTracking-Deadlock 741383d8ab9953c63d42ebff59b51ea180805e1f.
"""
import unicodedata


def _key(label):
    return " ".join(unicodedata.normalize("NFKC", label).casefold().split())


_HEROES = (
    (1, 'hero_inferno', 'Infernus', 'Инфернус'),
    (2, 'hero_gigawatt', 'Seven', 'Семь'),
    (3, 'hero_hornet', 'Vindicta', 'Виндикта'),
    (4, 'hero_ghost', 'Lady Geist', 'Леди Гайст'),
    (6, 'hero_atlas', 'Abrams', 'Абрамс'),
    (7, 'hero_wraith', 'Wraith', 'Тень'),
    (8, 'hero_forge', 'McGinnis', 'Макгиннис'),
    (10, 'hero_chrono', 'Paradox', 'Парадокс'),
    (11, 'hero_dynamo', 'Dynamo', 'Динамо'),
    (12, 'hero_kelvin', 'Kelvin', 'Кельвин'),
    (13, 'hero_haze', 'Haze', 'Пелена'),
    (14, 'hero_astro', 'Holliday', 'Холлидей'),
    (15, 'hero_bebop', 'Bebop', 'Бибоп'),
    (16, 'hero_nano', 'Calico', 'Калико'),
    (17, 'hero_orion', 'Grey Talon', 'Серый Коготь'),
    (18, 'hero_krill', 'Mo & Krill', 'Мо и Мелкий'),
    (19, 'hero_shiv', 'Shiv', 'Заточка'),
    (20, 'hero_tengu', 'Ivy', 'Плющик'),
    (21, 'hero_kali', 'Kali'),
    (25, 'hero_warden', 'Warden', 'Дозорный'),
    (27, 'hero_yamato', 'Yamato', 'Ямато'),
    (31, 'hero_lash', 'Lash', 'Хлыст'),
    (35, 'hero_viscous', 'Viscous', 'Вязкус'),
    (38, 'hero_gunslinger', 'Gunslinger'),
    (39, 'hero_yakuza', 'The Boss'),
    (46, 'hero_genericperson', 'Generic Person'),
    (48, 'hero_wrecker', 'Wrecker', 'Крушитель'),
    (49, 'hero_rutger', 'Rutger'),
    (50, 'hero_synth', 'Pocket', 'Карман'),
    (51, 'hero_thumper', 'Thumper'),
    (52, 'hero_mirage', 'Mirage', 'Мираж'),
    (53, 'hero_slork', 'Fathom', 'Фатом'),
    (54, 'hero_cadence', 'Cadence'),
    (55, 'hero_targetdummy', 'TargetDummy', 'Манекен-мишень'),
    (56, 'hero_bomber', 'Bomber'),
    (57, 'hero_shieldguy', 'Shield Guy'),
    (58, 'hero_viper', 'Vyper', 'Гадюка'),
    (59, 'hero_vandal', 'Vandal'),
    (60, 'hero_magician', 'Sinclair', 'Синклер'),
    (61, 'hero_trapper', 'Trapper', 'Ловец'),
    (62, 'hero_operative', 'Raven', 'Ворон'),
    (63, 'hero_vampirebat', 'Mina', 'Мина'),
    (64, 'hero_drifter', 'Drifter', 'Скиталец'),
    (65, 'hero_priest', 'Venator', 'Венатор'),
    (66, 'hero_frank', 'Victor', 'Виктор'),
    (67, 'hero_bookworm', 'Paige', 'Пейдж'),
    (68, 'hero_boho', 'Boho'),
    (69, 'hero_doorman', 'The Doorman', 'Швейцар'),
    (70, 'hero_skyrunner', 'Skyrunner'),
    (71, 'hero_swan', 'Swan'),
    (72, 'hero_punkgoat', 'Billy', 'Билли'),
    (73, 'hero_druid', 'Druid'),
    (74, 'hero_graf', 'Graf'),
    (75, 'hero_fortuna', 'Fortuna'),
    (76, 'hero_necro', 'Graves', 'Грейвс'),
    (77, 'hero_fencer', 'Apollo', 'Аполлон'),
    (78, 'hero_deadpack', 'Deadman Danny', 'Дохлый Дэнни'),
    (79, 'hero_familiar', 'Rem', 'Дрём'),
    (80, 'hero_werewolf', 'Silver', 'Сильвер'),
    (81, 'hero_unicorn', 'Celeste', 'Селеста'),
    (82, 'hero_opera', 'Opera'),
    (84, 'hero_ratking', 'Rat King', 'Крысиный король'),
    (85, 'hero_chessmaster', 'Solomon', 'Соломон'),
    (86, 'hero_artist', 'Violet', 'Виолетта'),
    (87, 'hero_nurse', 'Nurse Harrow', 'Сестра Хэрроу'),
    (88, 'hero_baba', 'Baba', 'Буся'),
)

_ids = {}
for ident, *labels in _HEROES:
    for label in labels:
        _ids.setdefault(_key(label), set()).add(ident)
_UNIQUE = {name: next(iter(ids)) for name, ids in _ids.items() if len(ids) == 1}


def panorama_hero_id(name):
    return _UNIQUE.get(_key(name)) if isinstance(name, str) else None


def hero_display_name(ident):
    return next((row[2] for row in _HEROES if row[0]==ident),None)
