"""Adapt the pinned POV archive for late Panorama match IDs and safe vMix rollback."""


def patch_match_transition(package, replace_once):
    desk = package / 'pop_roster_desk.py'
    sync = package / 'camera_native_sync.py'
    replace_once(desk, '''            if match_id != self.match_id and self.match_id:
                self._manual_missing.clear()
            self._manual_missing.intersection_update(names)
            self._detected_missing.clear()
            self._applied_missing.clear()
            self._camera_roster = None
''', '''            identified = (self.source.currentData() == 'remote' and not self.match_id
                          and bool(match_id) and names == self.names and bool(names))
            if identified:
                # Panorama can identify an already-published lineup during the vMix write.
                if not self._preview_job and self.job == self._current_job():
                    self.job = self.job[0], match_id, names
                    self.sync.identify_match(match_id)
            else:
                if match_id != self.match_id and self.match_id:
                    self._manual_missing.clear()
                self._manual_missing.intersection_update(names)
                self._detected_missing.clear()
                self._applied_missing.clear()
                self._camera_roster = None
''')
    replace_once(desk, '''    def _valid(self):
        if self.job is None or self.peers.remote_sorting(self.job[0]):
''', '''    def _valid_vmix(self):
        return (self.job is not None and self.job[0] == self._current_job()[0]
                and not self.peers.remote_sorting(self.job[0]))

    def _valid(self):
        if not self._valid_vmix():
''')
    replace_once(desk, '''            return (self.job[0] == self._current_job()[0]
                    and self.room_import.generation == self._room_generation
''', '''            return (self.room_import.generation == self._room_generation
''')
    replace_once(desk, 'self.sync.recover(endpoint, preset, validate=self._valid)',
                 'self.sync.recover(endpoint, preset, validate=self._valid_vmix)')
    replace_once(desk, 'self.sync.recover(endpoint, self.setup.preset, validate=self._valid)',
                 'self.sync.recover(endpoint, self.setup.preset, validate=self._valid_vmix)')
    replace_once(desk, 'selected_inputs=True, validate=self._valid)\n',
                 'selected_inputs=True, validate=self._valid,\n'
                 '                            validate_recovery=self._valid_vmix)\n')
    replace_once(desk, 'fixed_slots=True, validate=self._valid)\n',
                 'fixed_slots=True, validate=self._valid,\n'
                 '                        validate_recovery=self._valid_vmix)\n')

    replace_once(sync, "    def _begin(self, mode, endpoint, preset, pairs, validate, authorize, *, match_id='', journal=None, restore=False, fixed_slots=False, selected_inputs=False):\n",
                 '''    def _begin(self, mode, endpoint, preset, pairs, validate, authorize, *, match_id='', journal=None,
               restore=False, fixed_slots=False, selected_inputs=False, validate_recovery=None):
''')
    replace_once(sync, '        self._validate = validate\n',
                 '        self._validate = validate\n'
                 '        self._validate_recovery = validate_recovery if validate_recovery is not None else validate\n')
    replace_once(sync, '''    def start(self, endpoint, preset, pairs, *, validate=None, authorize=None, match_id='', fixed_slots=False, selected_inputs=False):
        return self._begin('sync', endpoint, preset, pairs, validate, authorize, match_id=match_id, fixed_slots=fixed_slots,
                           selected_inputs=selected_inputs)
''', '''    def start(self, endpoint, preset, pairs, *, validate=None, authorize=None, match_id='', fixed_slots=False,
              selected_inputs=False, validate_recovery=None):
        return self._begin('sync', endpoint, preset, pairs, validate, authorize, match_id=match_id, fixed_slots=fixed_slots,
                           selected_inputs=selected_inputs, validate_recovery=validate_recovery)

    def identify_match(self, match_id):
        if self._mode == 'sync' and not self._match_id:
            self._match_id = match_id
''')
    replace_once(sync, '            valid = self._validate is None or self._validate()\n',
                 '''            # The roster can change and still leave the same vMix preset safe to restore.
            validate = self._validate_recovery if self._mode == 'recover' else self._validate
            valid = validate is None or validate()
''')
