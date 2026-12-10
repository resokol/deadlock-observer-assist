"""One session-owned Source 2 search path, independent of the selected DMM profile."""

from pathlib import Path
import os
import re
import shutil
import tempfile


SESSION = 'dhm_session'
BEGIN = b'// Deadlock HUD Manager - session start'
END = b'// Deadlock HUD Manager - session end'
TOKEN = re.compile(rb'//[^\r\n]*|/\*.*?\*/|"(?:\\.|[^"\\])*"|\[[^\]\r\n]*\]|[{}]|[^\s{}"]+', re.S)


def _paths(data):
    """Locate only the direct GameInfo/FileSystem/SearchPaths block, retaining byte offsets."""
    stack, previous, blocks = [], b'', []
    start = None
    target = [b'gameinfo', b'filesystem', b'searchpaths']
    for match in TOKEN.finditer(data, 3 if data.startswith(b'\xef\xbb\xbf') else 0):
        token = match[0]
        if token.startswith((b'//', b'/*')):
            continue
        if token == b'{':
            stack.append(previous)
            if stack == target:
                start = match.end()
            elif start is not None:
                raise ValueError('Вложенный блок в SearchPaths Deadlock.')
        elif token == b'}':
            if not stack:
                raise ValueError('Повреждён gameinfo.gi Deadlock.')
            if stack == target:
                blocks.append((start, match.start()))
                start = None
            stack.pop()
        previous = token.strip(b'"').lower()
    if stack or len(blocks) != 1:
        raise ValueError('Не найден однозначный раздел FileSystem / SearchPaths в gameinfo.gi.')
    return blocks[0]


def _block(newline, roles):
    lines = [BEGIN, *(key + b' citadel' for key in roles), b'Game citadel/dhm_session', END]
    return newline + newline.join(b'\t\t\t' + line for line in lines) + newline


def _owned(body):
    for newline in (b'\r\n', b'\n'):
        for roles in ((), (b'Mod',), (b'Write',), (b'Mod', b'Write')):
            block = _block(newline, roles)
            if block in body and body.count(BEGIN) == body.count(END) == 1:
                return block
    if BEGIN in body or END in body:
        raise ValueError('Секция сессии HUD изменена другим приложением. Проверьте gameinfo.gi.')
    return None


def has_mod_profile(citadel):
    data = (citadel / 'gameinfo.gi').read_bytes()
    start, end = _paths(data)
    body = data[start:end]
    return bool(re.search(rb'(?i)(?:^|[\s{])"?Game"?\s+"?citadel[/\\]addons\d*[/\\]profile_[^\s"}]+',
                          re.sub(rb'//[^\r\n]*|/\*.*?\*/', b' ', body, flags=re.S)) or
                b'deadlock mod manager - start' in data.lower())


def plan(citadel, *, data_only=False, private_only=False):
    config = citadel / 'gameinfo.gi'
    data = config.read_bytes()
    start, end = _paths(data)
    body = data[start:end]
    private = citadel / SESSION / ('pak01_dir.vpk' if data_only else 'pak88_dir.vpk')
    if _owned(body):
        return private, None
    tokens = [m for m in TOKEN.finditer(body) if not m[0].startswith((b'//', b'/*'))]
    # A conditional entry does not establish a default for every Windows launch.
    entries = []
    pos = insert_at = 0
    before_regular_paths = True
    while pos < len(tokens):
        if pos + 1 >= len(tokens):
            raise ValueError('Неполная запись SearchPaths в gameinfo.gi.')
        key, value = (token[0].strip(b'"').lower() for token in tokens[pos:pos + 2])
        pos += 2
        if pos < len(tokens) and tokens[pos][0].startswith(b'['):
            pos += 1
        else:
            entries.append((key, value.replace(b'\\', b'/')))
        if before_regular_paths and key in (b'game_language', b'game_uilanguage', b'game_lowviolence'):
            insert_at = tokens[pos - 1].end()
            comment = re.match(rb'[ \t]*//[^\r\n]*', body[insert_at:])
            if comment:
                insert_at += comment.end()
        else:
            before_regular_paths = False
    games = [v for k, v in entries if k == b'game']
    if b'citadel' not in games:
        raise ValueError('В SearchPaths не найден основной каталог Game citadel.')
    roles = tuple(key for key in (b'Mod', b'Write') if not any(k == key.lower() for k, _ in entries))
    legacy = citadel / 'addons' / 'pak88_dir.vpk'
    if not data_only and not private_only and games[0] == b'citadel/addons' and not roles and not any(
            p.name.lower() != legacy.name for p in legacy.parent.glob('*_dir.vpk')):
        return legacy, None
    newline = b'\r\n' if b'\r\n' in data else b'\n'
    offset = start + insert_at
    return private, (data, data[:offset] + _block(newline, roles) + data[offset:])


def replace(config, original, changed):
    if config.is_symlink() or config.parent.is_symlink():
        raise ValueError('Символьная ссылка на gameinfo.gi не поддерживается.')
    with tempfile.NamedTemporaryFile(dir=config.parent, prefix='.dhm-', delete=False) as out:
        stage = Path(out.name)
        try:
            out.write(changed)
            out.flush()
            os.fsync(out.fileno())
        except BaseException:
            out.close()
            stage.unlink(missing_ok=True)
            raise
    try:
        shutil.copymode(config, stage)
        if config.read_bytes() != original:
            raise RuntimeError('gameinfo.gi изменился во время запуска. Повторите запуск Deadlock.')
        os.replace(stage, config)
    finally:
        stage.unlink(missing_ok=True)


def remove(citadel):
    config = citadel / 'gameinfo.gi'
    try:
        data = config.read_bytes()
    except FileNotFoundError:
        return
    if BEGIN not in data and END not in data:
        return
    start, end = _paths(data)
    block = _owned(data[start:end])
    if block:
        replace(config, data, data[:start] + data[start:end].replace(block, b'', 1) + data[end:])
