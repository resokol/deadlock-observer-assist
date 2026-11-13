"""Hotkey parsing is portable; registration is supplied by the Windows adapter."""


def parse_hotkey(text):
    parts = [p.strip().upper() for p in text.split('+')]
    if not parts or len(parts) != len(set(parts)):
        raise ValueError("Неверное сочетание клавиш")
    mods = 0
    mapping = {'ALT': 1, 'CTRL': 2, 'SHIFT': 4, 'WIN': 8}
    for part in parts[:-1]:
        if part not in mapping:
            raise ValueError("Модификаторы: Ctrl, Alt, Shift, Win")
        mods |= mapping[part]
    key = parts[-1]
    if key.startswith('F') and key[1:].isdigit() and 1 <= int(key[1:]) <= 24:
        vk = 0x70 + int(key[1:]) - 1
    elif len(key) == 1 and key.isascii() and key.isalnum():
        vk = ord(key)
    else:
        raise ValueError("Используйте букву, цифру или F1–F24")
    if mods == 0:
        raise ValueError("Добавьте модификатор, чтобы не перехватывать клавиши игры")
    return mods, vk
