import importlib.util
from pathlib import Path
import tempfile
import unittest

SOURCE = Path(__file__).resolve().parents[1] / 'native-hud' / 'panorama_fix.py'
spec = importlib.util.spec_from_file_location('panorama_fix', SOURCE)
fix = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fix)


class PanoramaRecoveryTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.game = Path(temporary.name) / 'citadel'
        self.pack = self.game / 'addons' / fix.PACK
        self.pack.parent.mkdir(parents=True)
        self.pack.write_bytes(b'community mod')
        self.notes = []

    def native_mount(self, citadel, **options):
        self.assertEqual(options, {'numbers':'local'})
        if self.pack.exists():
            raise RuntimeError(fix.CONFLICT)
        self.pack.write_bytes(b'native mode')
        return self.pack

    def recover(self, choice, mount=None):
        return fix._recover_mount(mount or self.native_mount, self.game, {'numbers':'local'},
                                  lambda _: choice, lambda: None, lambda *note: self.notes.append(note))

    def test_keep_exits_mount_without_touching_game_files(self):
        self.assertIsNone(self.recover('keep'))
        self.assertEqual(self.pack.read_bytes(), b'community mod')
        self.assertFalse(fix._backup_root(self.pack).exists())
        self.assertEqual(self.notes, [('keep',None)])

    def test_cancel_prevents_launch(self):
        with self.assertRaisesRegex(RuntimeError,'Запуск отменён'):
            self.recover('cancel')
        self.assertEqual(self.pack.read_bytes(), b'community mod')

    def test_consent_preserves_both_files_on_apply_and_restore(self):
        self.assertEqual(self.recover('apply'), self.pack)
        choice, backup = self.notes[0]
        self.assertEqual(choice, 'apply')
        self.assertEqual(backup.read_bytes(), b'community mod')
        self.assertEqual(self.pack.read_bytes(), b'native mode')
        parked = fix._restore_backup(self.pack, backup, fix._digest(self.pack))
        self.assertEqual(self.pack.read_bytes(), b'community mod')
        self.assertEqual(parked.read_bytes(), b'native mode')

    def test_failed_apply_restores_previous_file_if_slot_empty(self):
        def fail(*args, **kwargs):
            if self.pack.exists():
                raise RuntimeError(fix.CONFLICT)
            raise OSError('disk')
        with self.assertRaisesRegex(OSError,'disk'):
            self.recover('apply',fail)
        self.assertEqual(self.pack.read_bytes(), b'community mod')

    def test_failed_apply_preserves_new_third_party_file_and_prior_backup(self):
        def fail(*args, **kwargs):
            if self.pack.exists():
                raise RuntimeError(fix.CONFLICT)
            self.pack.write_bytes(b'new writer')
            raise OSError('locked')
        with self.assertRaisesRegex(RuntimeError,'Сохранённый пакет'):
            self.recover('apply',fail)
        self.assertEqual(self.pack.read_bytes(), b'new writer')
        self.assertEqual(next(fix._backup_root(self.pack).glob('*/' + fix.PACK)).read_bytes(), b'community mod')

    def test_concurrent_change_invalidates_choice_and_preserves_new_bytes(self):
        def choose(_):
            self.pack.write_bytes(b'updated mod')
            return 'apply'
        with self.assertRaisesRegex(RuntimeError,'во время выбора'):
            fix._recover_mount(self.native_mount,self.game,{'numbers':'local'},choose,lambda:None,lambda *_:None)
        self.assertEqual(self.pack.read_bytes(), b'updated mod')

    def test_unrelated_native_errors_propagate(self):
        def fail(*args, **kwargs):
            raise RuntimeError('Нет Steam')
        with self.assertRaisesRegex(RuntimeError,'Нет Steam'):
            self.recover('keep', fail)
        self.assertFalse(self.notes)

    def test_restore_cannot_overwrite_file_appearing_after_confirmation(self):
        backup = fix._archive(self.pack, fix._digest(self.pack))
        self.pack.write_bytes(b'another package')
        with self.assertRaises(FileExistsError):
            fix._restore_backup(self.pack, backup, None)
        self.assertEqual(backup.read_bytes(), b'community mod')
        self.assertEqual(self.pack.read_bytes(), b'another package')


if __name__ == '__main__':
    unittest.main()
