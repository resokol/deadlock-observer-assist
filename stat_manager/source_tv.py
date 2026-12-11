"""Run the existing SourceTV decoder without a HUD Manager process."""

import json
from math import isfinite
from pathlib import Path
import re
from shutil import which
import subprocess
from threading import Thread

import observer_assist

if __package__:
    from .hero_names import hero_display_name
else:
    from hero_names import hero_display_name


RUNTIME = Path(observer_assist.__file__).with_name('source_tv')


def validate_match_id(value):
    if not isinstance(value, str) or not re.fullmatch(r'[0-9]{1,20}', value) or not int(value):
        raise ValueError('Укажите числовой Match ID для SourceTV.')
    return str(int(value))


def match_snapshot(match_id, record):
    teams = {2: [], 3: []}
    for player in record.get('players', []):
        side = player.get('team')
        if side in teams:
            row = {**player, 'souls': player.get('netWorth'), 'healing': player.get('heroHealing')}
            if not row.get('hero') and (hero:=hero_display_name(row.get('heroId'))):row['hero']=hero
            teams[side].append(row)
    seconds = record.get('gameSeconds')
    clock = None
    if type(seconds) in (int, float) and isfinite(seconds) and seconds >= 0:
        minute, second = divmod(int(seconds), 60)
        clock = f'{minute:02d}:{second:02d}'
    return {'version': 1, 'status': 'live' if any(teams.values()) else 'waiting',
            'matchId': match_id, 'gameClock': clock,
            **({'firstBlood':record['firstBlood']} if str(record.get('matchId'))==str(match_id) and record.get('firstBlood') else {}),
            'teams': [{'side': side, 'players': rows} for side, rows in teams.items()]}


def read_records(match_id, receive, stopped):
    bundled = RUNTIME / 'node.exe'
    node = str(bundled) if bundled.is_file() else which('node')
    if not node or not (RUNTIME / 'node_modules' / '@deademx' / 'deadlock').is_dir():
        receive({'type': 'error', 'message': 'Для SourceTV нужны Node.js 22+ и установленный парсер.'})
        return
    try:
        with subprocess.Popen([node, str(RUNTIME / 'reader.mjs'), match_id], cwd=RUNTIME,
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, encoding='utf-8',
                              creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0)) as process:
            def cancel():
                while process.poll() is None:
                    if stopped.wait(0.2):
                        process.terminate()
                        try:
                            process.wait(timeout=2)
                        except subprocess.TimeoutExpired:
                            process.kill()
                        return

            Thread(target=cancel, daemon=True).start()
            terminal = False
            for line in process.stdout:
                if stopped.is_set():
                    break
                try:
                    record = json.loads(line)
                except ValueError:
                    continue
                if isinstance(record, dict):
                    terminal |= record.get('type') in ('error', 'end')
                    receive(record)
            if not terminal and not stopped.is_set():
                receive({'type': 'error', 'message': 'Чтение SourceTV прервалось. Проверьте Match ID и парсер.'})
    except OSError:
        receive({'type': 'error', 'message': 'Не удалось запустить парсер SourceTV.'})
