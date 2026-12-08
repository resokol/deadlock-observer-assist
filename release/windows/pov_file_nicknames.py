"""Make tournament-file alias confirmation part of the operator's Apply flow."""


def patch_file_nicknames(package, replace_once):
    tournament = package / 'pop_tournament.py'
    desk = package / 'pop_roster_desk.py'

    # The existing file layout is one team per column, six players below
    # its header. Do not silently truncate the sheet at column H.
    replace_once(tournament, 'for col, team in enumerate(rows[0][:8]):',
                 'for col, team in enumerate(rows[0]):')
    replace_once(tournament, 'В строках 2–7 столбцов A–H нет игроков.',
                 'В строках 2–7 столбцов команд нет игроков.')

    replace_once(tournament,
                 '    def _mapping_loaded(self, source, names, players, error):',
                 '    def _mapping_loaded(self, source, names, players, error, *, only_missing=False):')
    replace_once(tournament, '''        ordered = sorted(players, key=lambda p: (p.team.casefold(), p.nick.casefold()))
        for slot, name in enumerate(names, 1):
''', '''        ordered = sorted(players, key=lambda p: (p.team.casefold(), p.nick.casefold()))
        lookup = tournament_lookup(players, aliases)
        if only_missing:
            hint = QLabel('Игровые ники могут отличаться от турнирных. Выберите участника списка для каждой позиции.')
            hint.setWordWrap(True)
            form.addRow(hint)
        for slot, name in enumerate(names, 1):
            if only_missing and lookup(name) is not None:
                continue
''')
    replace_once(tournament, '            choices.append(choice)\n', '            choices.append((name, choice))\n')
    replace_once(tournament, '''        if dialog.exec() == QDialog.DialogCode.Accepted and self.current_roster() == names:
            for name, choice in zip(names, choices):
''', '''        if (dialog.exec() == QDialog.DialogCode.Accepted and self.current_roster() == names
                and self.from_file and self.source.text().strip() == source):
            for name, choice in choices:
''')
    replace_once(tournament, "            self.status.setText('Сопоставления сохранены.')\n",
                 "            self.status.setText('Сопоставления сохранены.')\n"
                 "            return True\n"
                 "        return False\n")
    replace_once(desk, '''        if missing:
            self._done('Откройте «Ники игроков → Сопоставить игроков». Нет привязок: ' + ', '.join(missing))
            return
''', '''        if missing:
            # No vMix command has been issued yet. End the pending job
            # before opening the selector so the dialog is not disabled
            # by the busy-state guard. Keep the actual match/slot identity.
            initial = self.job
            preview = bool(self._preview_job)
            self._done('Откройте «Ники игроков → Сопоставить игроков». Нет привязок: ' + ', '.join(missing))
            if preview:
                return  # Preserve explicit pre-match camera preview behavior.
            if not self.tournament._mapping_loaded(source, names, players, '', only_missing=True):
                return
            if (self._current_job() != initial or self.tournament.source.text().strip() != source
                    or not self.tournament.from_file or not self.apply.isEnabled()):
                self.result.setText('Состав или источник изменился. Примените текущий состав.')
                return
            resolved = tuple(map(tournament_lookup(players, self.tournament.aliases(source)), names))
            remaining = [f'{slot} · {name}' for slot, (name, player) in enumerate(zip(names, resolved), 1)
                         if player is None]
            if remaining:
                self.result.setText('Не сопоставлены турнирные ники: ' + ', '.join(remaining))
                return
            # Read the file again before applying; preserve the game's slot
            # order and keep its nicknames intact for cameras/Companion.
            self._begin_apply(names)
            return
''')


def adapt_original_tests(tests, replace_once):
    # The legacy test deliberately tries an unmatched name before opening
    # the manual editor. Dismiss the new prompt to verify the same no-write
    # invariant, then exercise its original explicit mapping workflow.
    path = tests / 'test_pop_roster_desk.py'
    replace_once(path, '''    set_tournament_file(desk, f'http://127.0.0.1:{fake_api.server_port}/roster.csv')
    desk.apply.click()
    wait_for(lambda: desk.job is None)
    assert 'Steam nick' in desk.result.text() and not preset.writes
''', '''    set_tournament_file(desk, f'http://127.0.0.1:{fake_api.server_port}/roster.csv')
    monkeypatch.setattr(QDialog, 'exec', lambda dialog: QDialog.DialogCode.Rejected)
    desk.apply.click()
    wait_for(lambda: desk.job is None)
    assert 'Steam nick' in desk.result.text() and not preset.writes
''')
