"""Column selection dialog for the player table."""

import tkinter as tk
from tkinter import ttk

if __package__:
    from .table_layout import DEFAULT_COLUMNS, column_label
else:
    from table_layout import DEFAULT_COLUMNS, column_label


def choose_columns(root, options, current, colors, apply):
    dialog = tk.Toplevel(root)
    dialog.title('Колонки таблицы')
    dialog.transient(root)
    dialog.geometry('840x490')
    dialog.minsize(620, 400)
    dialog.configure(background=colors['shell'])
    form = ttk.Frame(dialog, padding=16)
    form.pack(fill='both', expand=True)
    form.columnconfigure(0, weight=1, uniform='columns')
    form.columnconfigure(2, weight=1, uniform='columns')
    form.rowconfigure(3, weight=1)
    chosen = list(current or DEFAULT_COLUMNS)
    query = tk.StringVar(master=dialog)
    available = []

    ttk.Label(form, text='Доступные показатели', style='Section.TLabel').grid(row=0, column=0, sticky='w')
    ttk.Label(form, text='Колонки таблицы', style='Section.TLabel').grid(row=0, column=2, sticky='w')
    ttk.Label(form, text='Поиск по названию, источнику или JSON-пути', style='Muted.TLabel').grid(
        row=1, column=0, sticky='w', pady=(6, 3))
    search = ttk.Entry(form, textvariable=query)
    search.grid(row=2, column=0, sticky='ew', pady=(0, 8))

    def lists(column):
        frame = ttk.Frame(form)
        frame.grid(row=3, column=column, sticky='nsew')
        result = tk.Listbox(frame, selectmode='extended', exportselection=False,
                            background=colors['field'], foreground=colors['text'],
                            selectbackground=colors['active'], selectforeground=colors['text'],
                            highlightbackground=colors['line'], highlightcolor=colors['accent'],
                            highlightthickness=1, relief='flat', font=('Segoe UI', 10))
        vertical = ttk.Scrollbar(frame, command=result.yview)
        horizontal = ttk.Scrollbar(frame, orient='horizontal', command=result.xview)
        result.configure(yscrollcommand=vertical.set, xscrollcommand=horizontal.set)
        result.grid(row=0, column=0, sticky='nsew')
        vertical.grid(row=0, column=1, sticky='ns')
        horizontal.grid(row=1, column=0, sticky='ew')
        frame.rowconfigure(0, weight=1)
        frame.columnconfigure(0, weight=1)
        return result

    catalog = lists(0)
    selected = lists(2)
    actions = ttk.Frame(form, padding=(10, 0))
    actions.grid(row=3, column=1, sticky='n')

    def refill_catalog(*_):
        terms = query.get().casefold().split()
        available[:] = [key for key, label in options.items() if key not in chosen and
                        all(term in f'{label} {key}'.casefold() for term in terms)]
        catalog.delete(0, 'end')
        catalog.insert('end', *(options[key] for key in available))

    def update_lists():
        refill_catalog()
        selected.delete(0, 'end')
        selected.insert('end', *(column_label(key) for key in chosen))

    def add(_=None):
        chosen.extend(available[index] for index in catalog.curselection())
        update_lists()

    def remove(_=None):
        for index in reversed(selected.curselection()):
            del chosen[index]
        update_lists()

    def move(direction):
        indexes = selected.curselection()
        if len(indexes) != 1:
            return
        index = indexes[0]
        new = index + direction
        if 0 <= new < len(chosen):
            chosen.insert(new, chosen.pop(index))
            update_lists()
            selected.selection_set(new)
            selected.see(new)

    def reset():
        chosen[:] = DEFAULT_COLUMNS
        update_lists()

    for title, command in (('Добавить →', add), ('← Убрать', remove), ('Выше', lambda: move(-1)),
                           ('Ниже', lambda: move(1))):
        ttk.Button(actions, text=title, command=command).pack(fill='x', pady=(0, 6))
    catalog.bind('<Double-Button-1>', add)
    selected.bind('<Double-Button-1>', remove)
    query.trace_add('write', refill_catalog)
    update_lists()

    notice = ttk.Label(form, style='ErrorBanner.TLabel', wraplength=590)

    def save():
        if not chosen:
            notice.configure(text='Добавьте хотя бы одну колонку.')
        else:
            try:
                apply(chosen)
            except OSError:
                notice.configure(text='Не удалось сохранить колонки. Проверьте права на папку настроек DSM.')
            else:
                dialog.destroy()
                return
        notice.grid(row=4, columnspan=3, sticky='ew', pady=(8, 0))

    footer = ttk.Frame(form)
    footer.grid(row=5, columnspan=3, sticky='ew', pady=(12, 0))
    ttk.Button(footer, text='По умолчанию', command=reset).pack(side='left')
    ttk.Button(footer, text='Применить', command=save, style='Accent.TButton').pack(side='right')
    ttk.Button(footer, text='Отмена', command=dialog.destroy).pack(side='right', padx=8)
    dialog.bind('<Escape>', lambda _: dialog.destroy())
    dialog.wait_visibility()
    dialog.grab_set()
    search.focus_set()
    dialog.wait_window()
