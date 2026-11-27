"""Tk activation dialog for the installed Stat Manager."""

import json
import os
from pathlib import Path
from queue import SimpleQueue
from tkinter import StringVar, TclError, Toplevel, ttk

from observer_assist.activation import extract_activation_code
from observer_assist.activation_access import ProductAccess, expiry_label
from observer_assist.companion_update import fetch_update


class LicenseSettings:
    def __init__(self, path):
        self.path = Path(path)
        self.data = json.loads(self.path.read_text(encoding='utf-8')) if self.path.exists() else {}
        if not isinstance(self.data, dict):
            raise ValueError('Некорректные данные активации Stat Manager.')

    def value(self, key, default, *, type):
        value = self.data.get(key, default)
        return value if isinstance(value, type) else default

    def setValue(self, key, value):
        self.data[key] = value

    def remove(self, key):
        self.data.pop(key, None)

    def sync(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        stage = self.path.with_suffix('.tmp')
        stage.write_text(json.dumps(self.data), encoding='utf-8')
        os.replace(stage, self.path)


class ActivationWindow:
    def __init__(self, root, access):
        self.access = access
        self.dialog = Toplevel(root)
        if root.winfo_viewable():
            self.dialog.transient(root)
        self.dialog.title('Активация Deadlock Stat Manager')
        self.dialog.resizable(False, False)
        self.jobs = SimpleQueue()
        self.accepted = False
        self.pending = False
        content = ttk.Frame(self.dialog, padding=18)
        content.pack(fill='both', expand=True)
        ttk.Label(content, text='Код активации dhma1_…').pack(anchor='w')
        field = ttk.Frame(content)
        field.pack(fill='x', pady=8)
        self.code = ttk.Entry(field, width=38, show='•')
        self.code.pack(side='left', fill='x', expand=True)
        self.paste_button = ttk.Button(field, text='Вставить код', command=self.paste_code)
        self.paste_button.pack(side='left', padx=(8, 0))
        self.code.focus_set()
        self.status = StringVar(value=expiry_label(access.record))
        ttk.Label(content, textvariable=self.status, wraplength=360).pack(anchor='w')
        actions = ttk.Frame(content)
        actions.pack(fill='x', pady=(12, 0))
        self.redeem = ttk.Button(actions, text='Активировать', command=self.activate)
        self.redeem.pack(side='left')
        self.renew = ttk.Button(actions, text='Продлить доступ', command=self.refresh)
        if access.record:
            self.renew.pack(side='left', padx=8)
        ttk.Button(actions, text='Закрыть', command=self.dialog.destroy).pack(side='right')
        self.dialog.bind('<Return>', lambda _: self.activate())
        self.dialog.grab_set()

    def set_code(self, code):
        self.code.delete(0, 'end')
        self.code.insert(0, code)

    def paste_code(self):
        try:
            code = extract_activation_code(self.dialog.clipboard_get())
        except TclError:
            self.status.set('В буфере обмена нет текста.')
            return
        except ValueError as exc:
            self.status.set(str(exc))
            return
        self.set_code(code)
        self.code.focus_set()
        self.status.set('Код вставлен.')

    def activate(self):
        try:
            code = extract_activation_code(self.code.get())
        except ValueError as exc:
            self.status.set(str(exc))
            return
        self.set_code(code)
        self.start(lambda: self.access.redeem(code))

    def refresh(self):
        identifier = self.access.record['license']
        self.start(lambda: self.access.renew(identifier))

    def start(self, operation):
        if self.pending:
            return
        self.pending = True
        self.status.set('Связываемся с сервером активации…')
        self.redeem.configure(state='disabled')
        self.renew.configure(state='disabled')
        fetch_update(operation, lambda result, error: self.jobs.put((result, error)))
        self.dialog.after(100, self.poll)

    def poll(self):
        if self.jobs.empty():
            self.dialog.after(100, self.poll)
            return
        result, error = self.jobs.get()
        self.pending = False
        if not error:
            try:
                self.access.save(result)
            except (OSError, ValueError) as exc:
                error = exc
        if error:
            self.status.set(str(error))
            self.redeem.configure(state='normal')
            self.renew.configure(state='normal')
        else:
            self.accepted = True
            self.dialog.destroy()

    def open(self):
        self.dialog.wait_window()
        return self.accepted


def authorize_stat(root, release, path):
    access = ProductAccess(release, LicenseSettings(path))
    return access if access.usable or ActivationWindow(root, access).open() else None
