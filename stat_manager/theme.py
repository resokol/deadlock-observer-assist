"""The two palettes used by the Stat Manager desktop window."""

import base64
import struct
import tkinter as tk
from pathlib import Path
from tkinter import ttk


PALETTES = {
    'dark': {
        'shell': '#161e26', 'panel': '#1b2630', 'field': '#131c24', 'hover': '#263841',
        'heading': '#202e39', 'row': '#19232d', 'line': '#354653', 'text': '#e8f0f2',
        'muted': '#a5b6bf', 'quiet': '#8299a5', 'accent': '#a2e3d8', 'primary': '#91d9ca',
        'ink': '#142824', 'active': '#233f3e',
    },
    'light': {
        'shell': '#f8fafb', 'panel': '#ffffff', 'field': '#f3f7f8', 'hover': '#e6eff1',
        'heading': '#eaf1f3', 'row': '#f4f8f9', 'line': '#c9d7dc', 'text': '#182834',
        'muted': '#425965', 'quiet': '#526a76', 'accent': '#176354', 'primary': '#216d5d',
        'ink': '#ffffff', 'active': '#daeee7',
    },
}
ICONS = {
    'light': (
        '.......#.......', '.......#.......', '..#.........#..', '...#..###..#...',
        '.....#...#.....', '....#.....#....', '....#.....#....', '##..#.....#..##',
        '....#.....#....', '....#.....#....', '.....#...#.....', '...#..###..#...',
        '..#.........#..', '.......#.......', '.......#.......',
    ),
    'dark': (
        '.......###.....', '.....##..#.....', '...##...#......', '..#.....#......',
        '..#....#.......', '.#.....#.......', '.#.....#.......', '.#......#......',
        '.#......##.....', '..#.......####.', '..#..........#.', '...#........#..',
        '....##....##...', '......####.....', '...............',
    ),
}


def app_icon(root):
    """Read the existing app icon's 32px PNG for the window header."""
    try:
        data = Path(__file__).with_name('dsm.ico').read_bytes()
        _, _, count = struct.unpack_from('<HHH', data)
        for index in range(count):
            width, height, _, _, _, _, length, offset = struct.unpack_from('<BBBBHHII', data, 6 + 16 * index)
            if width == height == 32:
                png = base64.b64encode(data[offset:offset + length]).decode('ascii')
                return tk.PhotoImage(master=root, data=png)
    except (OSError, struct.error, tk.TclError):
        pass
    return None


def theme_icon(root, name, color):
    mask = ICONS[name]
    image = tk.PhotoImage(master=root, width=17, height=17)
    for y, row in enumerate(mask, 1):
        for x, char in enumerate(row, 1):
            if char == '#':
                image.put(color, (x, y))
    return image


def apply_theme(root, style, name, menu):
    colors = PALETTES[name]
    shell, panel, field, line = (colors[key] for key in ('shell', 'panel', 'field', 'line'))
    text, muted, accent = (colors[key] for key in ('text', 'muted', 'accent'))
    primary, ink, active, hover = (colors[key] for key in ('primary', 'ink', 'active', 'hover'))
    style.theme_use('clam')
    root.configure(background=shell)
    for option, color in {
        'background': field, 'foreground': text, 'selectBackground': active, 'selectForeground': text,
    }.items():
        root.option_add(f'*TCombobox*Listbox.{option}', color)
    menu.configure(background=panel, foreground=text, activebackground=active, activeforeground=accent,
                   borderwidth=1)
    style.configure('.', font=('Segoe UI', 10), background=panel, foreground=text,
                    bordercolor=line, lightcolor=line, darkcolor=line, troughcolor=field,
                    focuscolor=accent, selectbackground=active, selectforeground=text)
    style.configure('Shell.TFrame', background=shell)
    style.configure('Header.TFrame', background=panel, borderwidth=1, relief='solid')
    style.configure('Title.TLabel', font=('Segoe UI', 15, 'bold'))
    style.configure('Section.TLabel', font=('Segoe UI', 12, 'bold'))
    style.configure('Muted.TLabel', foreground=muted)
    style.configure('Status.TLabel', foreground=muted, background=shell)
    error_bg, error_text = ('#422a2e', '#ffd4d4') if name == 'dark' else ('#fff0ee', '#8d2929')
    style.configure('ErrorBanner.TLabel', background=error_bg, foreground=error_text,
                    font=('Segoe UI', 10, 'bold'), padding=(12, 9))
    style.configure('InfoBanner.TLabel', background=active, foreground=text, padding=(12, 8))
    for control in ('TButton', 'TMenubutton'):
        style.configure(control, padding=(10, 7), borderwidth=1, relief='flat', arrowcolor=muted)
        style.map(control, background=[('disabled', panel), ('pressed', active), ('active', hover)],
                  foreground=[('disabled', colors['quiet'])], bordercolor=[('focus', accent)])
    style.configure('Accent.TButton', background=primary, foreground=ink, font=('Segoe UI', 10, 'bold'))
    style.map('Accent.TButton', background=[('disabled', field), ('active', accent)],
              foreground=[('disabled', colors['quiet']), ('!disabled', ink)])
    style.layout('Theme.TRadiobutton', style.layout('TButton'))
    style.configure('Theme.TRadiobutton', padding=(8, 6), borderwidth=1, relief='flat')
    style.map('Theme.TRadiobutton', background=[('selected', active), ('active', hover)],
              bordercolor=[('focus', accent), ('selected', accent)])
    style.configure('TEntry', padding=(8, 6), fieldbackground=field, insertcolor=text)
    style.configure('TCombobox', padding=(8, 6), fieldbackground=field, arrowcolor=muted)
    for widget in ('TEntry', 'TCombobox'):
        style.map(widget, fieldbackground=[('readonly', field), ('!disabled', field)],
                  bordercolor=[('focus', accent)], foreground=[('readonly', text)])
    style.configure('TNotebook', background=shell, borderwidth=1, tabmargins=(0, 0, 0, 0))
    style.configure('TNotebook.Tab', background=shell, foreground=muted, padding=(16, 10))
    style.map('TNotebook.Tab', background=[('selected', active), ('active', hover)],
              foreground=[('selected', accent)], bordercolor=[('focus', accent)])
    style.configure('Treeview', background=panel, fieldbackground=panel, foreground=text, rowheight=29)
    style.map('Treeview', background=[('selected', active)], foreground=[('selected', text)])
    style.configure('Treeview.Heading', background=colors['heading'], foreground=muted,
                    font=('Segoe UI', 10, 'bold'), padding=(8, 7))
    style.map('Treeview.Heading', background=[('active', hover)], foreground=[('active', text)])
    for control in ('Vertical.TScrollbar', 'Horizontal.TScrollbar'):
        style.configure(control, background=colors['heading'], arrowcolor=muted)
        style.map(control, background=[('active', hover)])
