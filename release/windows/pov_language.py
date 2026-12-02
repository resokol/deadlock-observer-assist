"""Wire live language switching into the supported, patched POV desk."""


def patch_pov_language(package, replace_once):
    desk = package / 'pop_roster_desk.py'
    patch_language_selector(desk, replace_once)
    replace_once(desk, 'from .live_stats_panel import lan_interfaces\n',
                 'from .i18n_qt import USER_TEXT_ROLE\nfrom .live_stats_panel import lan_interfaces\n')
    replace_once(desk, "            self.network.addItem(f'{name} · {addr.ip}', str(addr))\n",
                 "            self.network.addItem(f'{name} · {addr.ip}', str(addr))\n"
                 '            self.network.setItemData(self.network.count() - 1, True, USER_TEXT_ROLE)\n')
    replace_once(desk, '''                if item.text() != text:
                    item.setText(text)
        self._preview_button_state()
''', '''                if column == 4:
                    camera_name = i < len(matches) and bool(matches[i].page)
                    item.setData(Qt.ItemDataRole.UserRole, None if camera_name else text)
                    if not camera_name and hasattr(self, 'language'):
                        text = self.language.tr(text)
                if item.text() != text:
                    item.setText(text)
        self._preview_button_state()

    def _translate_camera_statuses(self, *_):
        for row in range(self.table.rowCount()):
            item = self.table.item(row, 4)
            status = item.data(Qt.ItemDataRole.UserRole)
            if status is not None:
                item.setText(self.language.tr(status))
''')
    replace_once(desk, '        title_bar.addWidget(self.language.selector)\n', '''        title_bar.addWidget(self.language.selector)
        self.language.languageChanged.connect(self._translate_camera_statuses)
        self._translate_camera_statuses()
''')
    patch_picker_text(package, replace_once)


def patch_language_selector(desk, replace_once):
    replace_once(desk,
                 '        self._camera_source_changed()\n\n    @staticmethod\n    def _desk_panel',
                 '''        self._camera_source_changed()

        from .i18n_qt import LanguageController

        self.language = LanguageController(self, self.settings)
        title_bar.addWidget(self.language.selector)

    @staticmethod
    def _desk_panel''')


def patch_picker_text(package, replace_once):
    tournament = package / 'pop_tournament.py'
    replace_once(tournament,
                 "        path, _ = QFileDialog.getOpenFileName(self, 'Турнирные ники', '', 'Списки ников (*.txt *.csv *.tsv)')",
                 """        path, _ = QFileDialog.getOpenFileName(self, ui_text(self, 'Турнирные ники'), '',
                                              ui_text(self, 'Списки ников (*.txt *.csv *.tsv)'))""")
    replace_once(tournament, "            choice.addItem('Авто по игровому нику', '')\n",
                 "            choice.addItem(ui_text(self, 'Авто по игровому нику'), '')\n")
    replace_once(tournament, 'from .pov_nickname_picker import TournamentNicknamePicker\n',
                 'from .i18n_qt import ui_text\nfrom .pov_nickname_picker import TournamentNicknamePicker\n')
    placeholder = package / 'pop_placeholder.py'
    replace_once(placeholder, '''        path, _ = QFileDialog.getOpenFileName(self, 'Картинка для входов без вебки', '',
                                             'Изображения (*.png *.jpg *.jpeg *.webp *.bmp)')''',
                 '''        from .i18n_qt import ui_text

        path, _ = QFileDialog.getOpenFileName(self, ui_text(self, 'Картинка для входов без вебки'), '',
                                              ui_text(self, 'Изображения (*.png *.jpg *.jpeg *.webp *.bmp)'))''')
    replace_once(placeholder, "        self.image_name.setText(Path(path).name)",
                 "        self.image_name.setProperty('i18nUserData', True)\n        self.image_name.setText(Path(path).name)")
    for message in ('Выберите доступное изображение до 40 Мп.', 'Не удалось открыть изображение.'):
        replace_once(placeholder, f'            self.image_name.setText({message!r})',
                     f"            self.image_name.setProperty('i18nUserData', False)\n"
                     f'            self.image_name.setText({message!r})')
    room = package / 'camera_vdo_panel.py'
    replace_once(room, 'from .match_stats import is_lan_address\n',
                 'from .i18n_qt import USER_TEXT_ROLE\nfrom .match_stats import is_lan_address\n')
    replace_once(room, '''                    self.alias_guest.addItem(f'{name or "Без имени"} · {shown}', stream)
''', '''                    self.alias_guest.addItem(f'{name or "Без имени"} · {shown}', stream)
                    if name:
                        self.alias_guest.setItemData(self.alias_guest.count() - 1, True, USER_TEXT_ROLE)
''')
