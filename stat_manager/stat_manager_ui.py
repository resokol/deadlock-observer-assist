"""Desktop controls and data preview for Stat Manager."""

import csv
import io
import json
import tkinter as tk
from argparse import Namespace
from pathlib import Path
from queue import Empty, Queue
from secrets import token_urlsafe
from threading import Event, Thread
from tkinter import filedialog, messagebox, simpledialog, ttk

from observer_assist.activation_access import LeaseMonitor
from observer_assist.companion_update import config_for, fetch_update, install_update
from observer_assist.release_update import available_update

if __package__:
    from .stat_manager import PLAYER_HEADERS, panorama_endpoints, run
    from .source_tv import validate_match_id
    from .network_export import snapshot_payload, start_export
    from .field_view import field_rows, visible_fields
    from .theme import PALETTES, app_icon, apply_theme, theme_icon
    from .license_ui import ActivationWindow, authorize_stat
else:
    from stat_manager import PLAYER_HEADERS, panorama_endpoints, run
    from source_tv import validate_match_id
    from network_export import snapshot_payload, start_export
    from field_view import field_rows, visible_fields
    from theme import PALETTES, app_icon, apply_theme, theme_icon
    from license_ui import ActivationWindow, authorize_stat


APP_DIR = Path.home() / '.deadlock-stat-manager'
SETTINGS = APP_DIR / 'settings.json'
PANORAMA = 'Panorama по LAN'
SOURCE_TV = 'SourceTV по Match ID'
NO_EXPORT = 'Без записи'
ALL_SOURCES = 'Все источники'
FIELD_COLUMNS = ('Источник', 'Показатель', 'Значение', 'Путь JSON')
THEMES = {'light': 'Светлая тема', 'dark': 'Тёмная тема'}


def read_settings():
    try:
        value = json.loads(SETTINGS.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def write_settings(settings):
    APP_DIR.mkdir(exist_ok=True)
    staged = SETTINGS.with_suffix('.tmp')
    staged.write_text(json.dumps(settings, ensure_ascii=False), encoding='utf-8')
    staged.replace(SETTINGS)


def install_windows_paste(root):
    if root.tk.call('tk', 'windowingsystem') != 'win32':
        return

    def paste(event):
        if event.keycode == 0x56:
            event.widget.event_generate('<<Paste>>')
            return 'break'

    for name in ('Entry', 'TEntry', 'TCombobox', 'Spinbox', 'TSpinbox', 'Text'):
        root.bind_class(name, '<Control-KeyPress>', paste, add='+')


class StatManagerWindow:
    def __init__(self, root, access=None):
        self.root = root
        self.access = access
        self.release = config_for('dsm')
        root.title(f'Deadlock Stat Manager {self.release["version"]}')
        icon = Path(__file__).with_name('dsm.ico')
        if icon.is_file():
            try:
                root.iconbitmap(str(icon))
            except tk.TclError:
                pass
        root.geometry('1080x740')
        root.minsize(760, 600)
        self.events = Queue()
        self.stop_event = Event()
        self.worker = None
        self.snapshots = {}
        self.rows = []
        self.payload = snapshot_payload(self.snapshots, self.rows)
        self.export = None
        self.update_busy = False
        self.closing = False
        defaults = {'source_kind': PANORAMA, 'match_id': '', 'source': 'http://127.0.0.1:53557/api/v1/stats',
                    'template': '', 'csv': str(Path.home() / 'Deadlock Stats.csv'), 'mode': NO_EXPORT,
                    'tab': 'Статистика', 'credentials': '', 'sheet': '',
                    'export_address': '127.0.0.1/8', 'export_token': '',
                    'update_channel': self.release['channel']}
        saved = read_settings()
        theme = saved.pop('theme', 'dark')
        self.theme = tk.StringVar(master=root, value=theme if isinstance(theme, str) and theme in THEMES else 'dark')
        defaults.update(saved)
        defaults.pop('final_source', None)
        self.values = {key: tk.StringVar(master=root, value=value) for key, value in defaults.items()}
        self.style = ttk.Style(root)
        self.app_icon = app_icon(root)

        body = ttk.Frame(root, style='Shell.TFrame', padding=16)
        body.pack(fill='both', expand=True)
        toolbar = ttk.Frame(body, style='Header.TFrame', padding=(13, 8))
        toolbar.pack(fill='x', pady=(0, 14))
        if self.app_icon:
            ttk.Label(toolbar, image=self.app_icon).pack(side='left', padx=(0, 10))
        ttk.Label(toolbar, text='Deadlock Stat Manager', style='Title.TLabel').pack(side='left')
        ttk.Label(toolbar, text=self.release['version'], style='Muted.TLabel').pack(side='left', padx=(8, 0))

        connection = ttk.Frame(toolbar)
        connection.pack(side='right', padx=(8, 0))
        self.start_button = ttk.Button(connection, text='Подключить', command=self.start, style='Accent.TButton')
        self.stop_button = ttk.Button(connection, text='Остановить', command=self.stop, style='Accent.TButton',
                                      state='disabled')
        self.start_button.grid(row=0, column=0, sticky='ew')
        self.stop_button.grid(row=0, column=0, sticky='ew')
        self.stop_button.grid_remove()

        program_button = ttk.Menubutton(toolbar, text='Программа')
        self.program = tk.Menu(program_button, tearoff=False)
        self.program.add_command(label='Проверить обновления', command=self.check_updates)
        self.program.add_command(label='Адрес канала обновлений…', command=self.edit_channel)
        if access is not None:
            self.program.add_separator()
            self.program.add_command(label='Лицензия…', command=lambda: ActivationWindow(root, access).open())
            self.program.add_command(label='Отвязать лицензию от этого ПК…', command=self.detach_license)
            self.lease = LeaseMonitor(access)
            root.after(2000, self.check_license)
        program_button.configure(menu=self.program)
        program_button.pack(side='right', padx=(8, 0))
        theme_controls = ttk.Frame(toolbar)
        theme_controls.pack(side='right')
        self.theme_buttons = {}
        for name, label in THEMES.items():
            button = ttk.Radiobutton(theme_controls, text=label, compound='image', value=name,
                                     variable=self.theme, command=self.change_theme, style='Theme.TRadiobutton')
            button.pack(side='left', padx=(2, 0))
            self.theme_buttons[name] = button
        self.render_theme()
        root.protocol('WM_DELETE_WINDOW', self.close)

        self.tabs = ttk.Notebook(body)
        self.tabs.pack(fill='both', expand=True)
        self.setup = ttk.Frame(self.tabs, padding=16)
        self.preview = ttk.Frame(self.tabs, padding=12)
        self.raw = ttk.Frame(self.tabs, padding=12)
        self.fields = ttk.Frame(self.tabs, padding=12)
        self.tabs.add(self.setup, text='Настройки')
        self.tabs.add(self.preview, text='Игроки')
        self.tabs.add(self.raw, text='Входящие данные')
        self.tabs.add(self.fields, text='LAN-выдача')
        self.setup.columnconfigure(1, weight=1)
        ttk.Label(self.setup, text='Источник').grid(row=0, column=0, sticky='w')
        source = ttk.Combobox(self.setup, textvariable=self.values['source_kind'],
                              values=(PANORAMA, SOURCE_TV), state='readonly')
        source.grid(row=0, column=1, sticky='w', pady=8)
        source.bind('<<ComboboxSelected>>', self.show_source)
        self.input_fields = ttk.Frame(self.setup)
        self.input_fields.grid(row=1, columnspan=3, sticky='ew')
        self.input_fields.columnconfigure(1, weight=1)
        self.show_source()
        ttk.Label(self.setup, text='Выгрузка').grid(row=2, column=0, sticky='w')
        mode = ttk.Combobox(self.setup, textvariable=self.values['mode'],
                            values=(NO_EXPORT, 'CSV', 'Google Sheets'), state='readonly')
        mode.grid(row=2, column=1, sticky='w', pady=8)
        mode.bind('<<ComboboxSelected>>', self.show_destination)
        self.destination = ttk.Frame(self.setup)
        self.destination.grid(row=3, columnspan=3, sticky='ew')
        self.destination.columnconfigure(1, weight=1)
        self.show_destination()

        table_tools = ttk.Frame(self.preview)
        table_tools.pack(fill='x', pady=(0, 8))
        self.match = tk.StringVar(value='Матч не получен')
        ttk.Label(table_tools, text='Игроки', style='Section.TLabel').pack(side='left')
        self.mvp_name = tk.StringVar()
        ttk.Label(table_tools, textvariable=self.mvp_name).pack(side='left', padx=14)
        ttk.Label(table_tools, textvariable=self.match, style='Muted.TLabel').pack(side='left', padx=8)
        ttk.Button(table_tools, text='Копировать CSV', command=self.copy_csv).pack(side='right')
        headers = PLAYER_HEADERS
        self.table = self.scrollable_table(self.preview, columns=headers, show='headings')
        for index, title in enumerate(headers):
            self.table.heading(title, text=title)
            width = (115, 120, 105, 65, 36, 36, 36, 72, 72, 72)[index]
            self.table.column(title, width=width, minwidth=width, anchor='w' if index < 3 else 'e')

        self.build_fields()
        self.status = tk.StringVar(value='Укажите источник и нажмите «Подключить».')
        status = ttk.Frame(body, style='Shell.TFrame')
        status.pack(fill='x', pady=(12, 0))
        ttk.Label(status, textvariable=self.status, style='Status.TLabel').pack(side='left')
        ttk.Label(status, textvariable=self.match, style='Status.TLabel').pack(side='right')
        root.after(100, self.refresh)

    def build_fields(self):
        ttk.Label(self.fields, text='LAN-выдача', style='Section.TLabel').pack(anchor='w', pady=(0, 12))
        network = ttk.Frame(self.fields)
        network.pack(fill='x', pady=(0, 10))
        ttk.Label(network, text='IPv4 / префикс').pack(side='left')
        ttk.Entry(network, textvariable=self.values['export_address'], width=22).pack(side='left', padx=8)
        self.share = ttk.Button(network, text='Открыть доступ', command=self.toggle_export)
        self.share.pack(side='left')
        ttk.Button(network, text='Копировать URL общего JSON', command=self.copy_export).pack(side='right')
        ttk.Label(self.fields, text='Укажите локальный IPv4 с префиксом, например 192.168.1.31/24. '
                  'Для ссылок на отдельные поля выберите строку во «Входящих данных».',
                  style='Muted.TLabel', wraplength=660).pack(anchor='w')
        actions = ttk.Frame(self.raw)
        actions.pack(fill='x', pady=(0, 12))
        ttk.Label(actions, text='Входящие данные', style='Section.TLabel').pack(side='left')
        ttk.Button(actions, text='Сохранить JSON…', command=self.save_json).pack(side='right')
        ttk.Button(actions, text='Копировать общий JSON', command=self.copy_json).pack(side='right', padx=8)

        tools = ttk.Frame(self.raw)
        tools.pack(fill='x', pady=(0, 10))
        tools.columnconfigure(1, weight=1)
        ttk.Label(tools, text='Поиск').grid(row=0, column=0, sticky='w', padx=(0, 8))
        self.query = tk.StringVar()
        ttk.Entry(tools, textvariable=self.query, width=12).grid(row=0, column=1, sticky='ew')
        self.field_source = tk.StringVar(value=ALL_SOURCES)
        self.source_filter = ttk.Combobox(tools, textvariable=self.field_source, state='readonly', width=15,
                                         values=(ALL_SOURCES,))
        self.source_filter.grid(row=0, column=2, sticky='ew', padx=8)
        self.source_filter.bind('<<ComboboxSelected>>', lambda _: self.show_fields())
        self.field_count = tk.StringVar(value='Данные ещё не получены')
        ttk.Label(tools, textvariable=self.field_count, style='Muted.TLabel').grid(row=0, column=3, sticky='w')
        ttk.Button(tools, text='Копировать URL показателя', command=self.copy_field).grid(
            row=0, column=4, sticky='e', padx=(10, 0))

        self.field_table = self.scrollable_table(self.raw, columns=FIELD_COLUMNS, show='headings',
                                                 selectmode='browse')
        self.sort_column = None
        self.sort_descending = False
        self._field_payload = None
        self._field_rows = []
        for index, (name, width) in enumerate(zip(FIELD_COLUMNS, (135, 210, 150, 460))):
            self.field_table.heading(name, text=name, anchor='w',
                                     command=lambda column=index: self.sort_fields(column))
            self.field_table.column(name, width=width, anchor='w')
        self.query.trace_add('write', lambda *_: self.show_fields())
        self.tabs.bind('<<NotebookTabChanged>>', lambda _: self.show_fields())

    def render_theme(self):
        theme = self.theme.get()
        apply_theme(self.root, self.style, theme, self.program)
        colors = PALETTES[theme]
        self.theme_icons = {
            name: theme_icon(self.root, name, colors['accent'] if name == theme else colors['muted'])
            for name in THEMES
        }
        for name, button in self.theme_buttons.items():
            button.configure(image=self.theme_icons[name])

    def change_theme(self):
        self.render_theme()
        settings = read_settings()
        settings['theme'] = self.theme.get()
        try:
            write_settings(settings)
        except OSError as error:
            messagebox.showerror('Настройки', str(error), parent=self.root)

    def sort_fields(self, column):
        self.sort_descending = self.sort_column == column and not self.sort_descending
        self.sort_column = column
        for index, name in enumerate(FIELD_COLUMNS):
            arrow = (' ↓' if self.sort_descending else ' ↑') if column == index else ''
            self.field_table.heading(name, text=f'{name}{arrow}')
        self.show_fields()
        selected = self.field_table.selection()
        if selected:
            self.field_table.see(selected[0])

    def show_fields(self):
        if self.tabs.select() != str(self.raw):
            return
        selected_source = self.field_source.get()
        if self._field_payload is not self.payload:
            self._field_payload = self.payload
            self._field_rows = field_rows(self.payload)
            sources = {row[0] for row in self._field_rows}
            if selected_source != ALL_SOURCES:
                sources.add(selected_source)
            self.source_filter.configure(values=(ALL_SOURCES, *sorted(sources, key=str.casefold)))

        source = '' if selected_source == ALL_SOURCES else selected_source
        rows = visible_fields(self._field_rows, self.query.get(), source, self.sort_column, self.sort_descending)
        paths = tuple(row[3] for row in rows)
        previous = self.field_table.get_children()
        removed = set(previous).difference(paths)
        if removed:
            self.field_table.delete(*removed)
        previous_set = set(previous)
        for row in rows:
            path = row[3]
            if path not in previous_set:
                self.field_table.insert('', 'end', iid=path, values=row)
            elif tuple(self.field_table.item(path, 'values')) != row:
                self.field_table.item(path, values=row)
        if paths != previous:
            self.field_table.set_children('', *paths)
        self.field_count.set(f'Полей · {len(rows)}' if self.snapshots else 'Данные ещё не получены')

    def toggle_export(self):
        if self.export is not None:
            self.export.close()
            self.export = None
            self.share.configure(text='Открыть доступ')
            self.status.set('Сетевой экспорт остановлен.')
            return
        token = self.values['export_token'].get() or token_urlsafe(24)
        self.values['export_token'].set(token)
        try:
            self.save_settings()
            self.export = start_export(self.values['export_address'].get().strip(), token, lambda: self.payload)
        except (OSError, ValueError) as error:
            messagebox.showerror('Сетевой экспорт', str(error), parent=self.root)
            return
        self.share.configure(text='Остановить доступ')
        self.status.set(f'JSON доступен на {self.export.address}:{self.export.port}.')

    def copy_field(self):
        selected = self.field_table.selection()
        if selected:
            self.copy_export(selected[0])
        else:
            self.status.set('Выберите показатель во «Входящих данных».')

    def copy_export(self, pointer=None):
        if self.export is None:
            self.status.set('Откройте доступ, чтобы скопировать ссылку.')
            return
        self.copy(self.export.data_url(pointer))

    def save_settings(self):
        settings = {key: value.get().strip() for key, value in self.values.items()}
        settings['theme'] = self.theme.get()
        write_settings(settings)

    def edit_channel(self):
        from observer_assist.release_update import https_url

        current = self.values['update_channel']
        channel = simpledialog.askstring('Обновления', 'HTTPS-адрес канала DSM',
                                         initialvalue=current.get(), parent=self.root)
        if channel is None:
            return
        try:
            current.set(https_url(channel.strip()) if channel.strip() else self.release['channel'])
            self.save_settings()
        except (OSError, ValueError) as error:
            messagebox.showerror('Обновления', str(error), parent=self.root)

    def check_updates(self):
        if not self.release['updateKey']:
            messagebox.showinfo('Обновления', 'Для обновления нужна установленная сборка с ключом выпуска.',
                                parent=self.root)
            return
        channel = self.values['update_channel'].get() or self.release['channel']
        if not channel:
            self.edit_channel()
            channel = self.values['update_channel'].get()
        if channel:
            self.update_job(lambda: available_update(channel, self.release['updateKey'],
                                                     self.release['version'], product='dsm'), self.offer_update)

    def update_job(self, operation, complete, message='Проверяем обновления…'):
        if self.update_busy:
            return
        self.update_busy = True
        self.status.set(message)
        fetch_update(operation, lambda value, error: self.events.put(('update', (complete, value, error))))

    def offer_update(self, release):
        if release is None:
            messagebox.showinfo('Обновления', 'Установлена актуальная версия.', parent=self.root)
        elif messagebox.askyesno('Обновления', f'Скачать и установить версию {release.version}?', parent=self.root):
            from observer_assist.release_update import download_update

            self.update_job(lambda: download_update(release), self.apply_update)

    def apply_update(self, installer):
        try:
            self.save_settings()
            install_update(installer)
        except OSError as error:
            messagebox.showerror('Обновления', str(error), parent=self.root)
        else:
            self.close()

    def check_license(self):
        if self.closing:
            return
        try:
            valid = self.lease.valid()
        except (OSError, ValueError) as error:
            messagebox.showerror('Лицензия', str(error), parent=self.root)
            valid = False
        if valid:
            self.root.after(2000, self.check_license)
        else:
            self.close()

    def detach_license(self):
        if self.update_busy or not self.access.record:
            return
        if messagebox.askyesno('Перенос лицензии',
                               'Отвязать приложение от этого ПК? Для переноса понадобится исходный код.',
                               parent=self.root):
            identifier = self.access.record['license']
            self.update_job(lambda: self.access.detach(identifier), self.finish_detach,
                            'Отвязываем лицензию…')

    def finish_detach(self, _):
        self.access.revoke()
        self.close()

    def close(self):
        if self.closing:
            return
        self.closing = True
        self.stop_event.set()
        if self.export is not None:
            self.export.close()
        self.root.destroy()

    @staticmethod
    def scrollable_table(frame, **options):
        container = ttk.Frame(frame)
        container.pack(fill='both', expand=True)
        widget = ttk.Treeview(container, **options)
        vertical = ttk.Scrollbar(container, command=widget.yview)
        horizontal = ttk.Scrollbar(container, orient='horizontal', command=widget.xview)
        widget.configure(yscrollcommand=vertical.set, xscrollcommand=horizontal.set)
        widget.grid(row=0, column=0, sticky='nsew')
        vertical.grid(row=0, column=1, sticky='ns')
        horizontal.grid(row=1, column=0, sticky='ew')
        container.columnconfigure(0, weight=1)
        container.rowconfigure(0, weight=1)
        return widget

    def field(self, frame, row, label, key, action=None):
        ttk.Label(frame, text=label).grid(row=row, column=0, sticky='w', padx=(0, 12), pady=6)
        ttk.Entry(frame, textvariable=self.values[key]).grid(row=row, column=1, sticky='ew', pady=6)
        if action:
            ttk.Button(frame, text='Выбрать…', command=lambda: self.choose(key, action)).grid(
                row=row, column=2, padx=(8, 0))

    def choose(self, key, action):
        extension = 'json' if key == 'credentials' else 'csv'
        picker = filedialog.asksaveasfilename if action == 'save' else filedialog.askopenfilename
        options = {'initialdir': str(Path(__file__).parent)} if key == 'template' else {}
        selected = picker(defaultextension=f'.{extension}', filetypes=[(extension.upper(), f'*.{extension}')],
                          parent=self.root, **options)
        if selected:
            self.values[key].set(selected)

    def show_source(self, _=None):
        for child in self.input_fields.winfo_children():
            child.destroy()
        if self.values['source_kind'].get() == SOURCE_TV:
            self.field(self.input_fields, 0, 'Match ID', 'match_id')
            hint = 'Подключение напрямую к трансляции SourceTV. Задержка зависит от ретрансляции.'
        else:
            self.field(self.input_fields, 0, 'URL JSON из HUD Manager', 'source')
            hint = 'На ПК наблюдателя включите LAN-доступ в HUD Manager и скопируйте URL JSON матча.'
        ttk.Label(self.input_fields, text=hint, wraplength=650).grid(row=1, column=1, sticky='w', pady=(0, 8))

    def show_destination(self, _=None):
        for child in self.destination.winfo_children():
            child.destroy()
        mode = self.values['mode'].get()
        if mode == NO_EXPORT:
            return
        if mode == 'CSV':
            self.field(self.destination, 0, 'Файл для записи', 'csv', 'save')
        else:
            self.field(self.destination, 0, 'Ссылка Google Sheets', 'sheet')
            self.field(self.destination, 1, 'Вкладка', 'tab')
            self.field(self.destination, 2, 'Сервисный аккаунт', 'credentials', 'open')
        self.field(self.destination, 3, 'CSV-шаблон (необязательно)', 'template', 'open')
        ttk.Label(self.destination, text='Пустое поле даёт обычную таблицу игроков. Шаблон меняет раскладку выгрузки.',
                  wraplength=650).grid(row=4, column=1, sticky='w', pady=(0, 8))

    def start(self):
        settings = {key: value.get().strip() for key, value in self.values.items()}
        use_csv, use_sheet = settings['mode'] == 'CSV', settings['mode'] == 'Google Sheets'
        required = ('csv',) if use_csv else ('sheet', 'tab', 'credentials') if use_sheet else ()
        if any(not settings[key] for key in required):
            messagebox.showerror('Stat Manager', 'Заполните настройки выбранной выгрузки.', parent=self.root)
            return
        try:
            match_id = None
            if settings['source_kind'] == SOURCE_TV:
                match_id = validate_match_id(settings['match_id'])
            else:
                panorama_endpoints(settings['source'])
            self.save_settings()
        except (OSError, ValueError) as error:
            messagebox.showerror('Stat Manager', str(error), parent=self.root)
            return
        args = Namespace(**{**settings, 'match_id': match_id,
                            'template': Path(settings['template']) if settings['template'] and required else None,
                            'archive': APP_DIR / 'snapshots.jsonl', 'hidden_king_side': 3,
                            'csv': Path(settings['csv']) if use_csv else None,
                            'sheet': settings['sheet'] if use_sheet else None})
        self.snapshots = {}
        self.rows = []
        self.payload = snapshot_payload(self.snapshots, self.rows)
        self.show_table([])
        self.match.set('Ожидание данных')
        self.mvp_name.set('')
        self.stop_event.clear()
        self.start_button.configure(state='disabled')
        self.start_button.grid_remove()
        self.stop_button.configure(state='normal')
        self.stop_button.grid()
        self.status.set('Поиск трансляции SourceTV…' if match_id else 'Подключение к HUD Manager…')
        self.worker = Thread(target=self.collect, args=(args,), daemon=True)
        self.worker.start()
        self.tabs.select(self.raw)
        self.show_fields()

    def collect(self, args):
        try:
            run(args, stop=self.stop_event, observe=lambda key, value: self.events.put((key, value)))
        except Exception as error:
            self.events.put(('status', str(error)))
        finally:
            self.events.put(('stopped', None))

    def stop(self):
        self.stop_event.set()
        self.stop_button.configure(state='disabled')
        self.status.set('Остановка…')

    def refresh(self):
        changed = False
        while True:
            try:
                key, value = self.events.get_nowait()
            except Empty:
                break
            if key == 'status':
                self.status.set(value)
            elif key == 'update':
                complete, result, error = value
                self.update_busy = False
                self.status.set('')
                if error:
                    messagebox.showerror('Обновления', str(error), parent=self.root)
                else:
                    complete(result)
                    if self.closing:
                        return
            elif key == 'stopped':
                if self.stop_event.is_set():
                    self.status.set('Сбор остановлен.')
                self.start_button.configure(state='normal')
                self.stop_button.configure(state='disabled')
                self.stop_button.grid_remove()
                self.start_button.grid()
            elif key == 'table':
                self.rows = value
                changed = True
            elif key == 'players':
                self.show_table(value)
            elif key == 'mvp':
                status, name = value
                self.mvp_name.set(f'{status} · {name}' if name else '')
            elif self.snapshots.get(key, object()) != value:
                if value is not None and not self.snapshots:
                    self.status.set('Данные получены.')
                self.snapshots[key] = value
                changed = True
                if key == 'match' and isinstance(value, dict):
                    match_id = value.get('matchId')
                    if match_id:
                        self.match.set(f'Матч {match_id}')
                    elif value.get('teams'):
                        clock = value.get('gameClock') or 'таймер недоступен'
                        self.match.set(f'Текущий матч без ID · {clock}')
                    else:
                        self.match.set('Ожидание сигнала · последние полученные данные')
        if changed:
            self.payload = snapshot_payload(self.snapshots, self.rows)
            self.show_fields()
        self.root.after(100, self.refresh)

    def show_table(self, rows):
        existing = self.table.get_children()
        if existing:
            self.table.delete(*existing)
        for row in rows:
            self.table.insert('', 'end', values=row)

    def copy(self, text):
        self.root.clipboard_clear()
        self.root.clipboard_append(text)
        self.status.set('Скопировано.')

    def copy_csv(self):
        if self.rows:
            output = io.StringIO(newline='')
            csv.writer(output).writerows(self.rows)
            self.copy(output.getvalue())

    def copy_json(self):
        self.copy(json.dumps(self.payload, indent=2, ensure_ascii=False))

    def save_json(self):
        path = filedialog.asksaveasfilename(defaultextension='.json', filetypes=[('JSON', '*.json')])
        if path:
            try:
                Path(path).write_text(json.dumps(self.payload, indent=2, ensure_ascii=False), encoding='utf-8')
            except OSError as error:
                messagebox.showerror('Stat Manager', str(error))


def main():
    root = tk.Tk()
    root.withdraw()
    install_windows_paste(root)
    release = config_for('dsm')
    access = None
    if release.get('licenseKey') and release.get('activationRequired') is not False:
        try:
            access = authorize_stat(root, release, APP_DIR / 'activation.json')
        except (OSError, ValueError) as error:
            messagebox.showerror('Активация Deadlock Stat Manager', str(error), parent=root)
        if access is None:
            root.destroy()
            return 0
    StatManagerWindow(root, access)
    root.deiconify()
    root.mainloop()
    return 0


if __name__ == '__main__':
    main()
