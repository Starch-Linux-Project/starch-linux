import hashlib
import json
import pathlib
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'scripts/installer'))
import preflight
import bootstrap


class PackageRetention(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.state = pathlib.Path(directory.name)
        self.cache = self.state / 'cache'
        self.sync = self.state / 'db/sync'
        self.sync.mkdir(parents=True)
        (self.sync / 'core.db').write_bytes(b'original database')
        for key, value in [('STATE', self.state), ('PACKAGE_CACHE', self.cache)]:
            self.enterContext(patch.object(preflight, key, value))
        self.enterContext(patch.object(preflight, 'output', side_effect=['ext4', 'core']))
        self.payload = b'signed package contents'
        self.filename = 'sample-1.0-1-any.pkg.tar.zst'

    def retain(self):
        archives = {self.filename: (len(self.payload), hashlib.sha256(self.payload).hexdigest())}
        preflight.retain_packages(['pacman'], self.sync.parent, ['sample'], archives)

    def test_bootstrap_uses_only_retained_mirror_and_signed_package_policy(self):
        def download(argv):
            self.assertIn('-Sw', argv)
            (self.cache / self.filename).write_bytes(self.payload)

        with patch.object(preflight, 'command', side_effect=download):
            self.retain()
        config = (self.state / 'retained-pacman.conf').read_text()
        self.assertEqual([line for line in config.splitlines() if line.startswith('Server')],
                         ['Server = ' + self.cache.as_uri()])
        self.assertIn('SigLevel = Required DatabaseOptional', config)
        self.assertEqual((self.cache / 'core.db').read_bytes(), b'original database')

    def test_incomplete_or_changed_download_prevents_bootstrap(self):
        with patch.object(preflight, 'command',
                          side_effect=lambda argv: (self.cache / self.filename).write_bytes(b'other')):
            with self.assertRaisesRegex(RuntimeError, 'differs'):
                self.retain()
        self.assertFalse((self.state / 'retained-pacman.conf').exists())
        self.assertFalse((self.cache / self.filename).exists())

    def prepare_low_memory(self):
        target = self.state / 'target'
        (target / 'etc').mkdir(parents=True)
        (self.state / 'pacman.conf').write_bytes(b'config')
        digest = hashlib.sha256(self.payload).hexdigest()
        report = f'core linux 1 {self.filename} {len(self.payload)} {digest}'
        with patch.object(preflight, 'output', return_value=report), \
             patch.object(preflight, 'check_cosmic_closure'), patch.object(preflight, 'command') as command:
            preflight.resolve_and_retain(['pacman'], self.sync.parent, ['linux'], low_memory=True)
            command.assert_not_called()
        self.assertFalse(self.cache.exists())
        (self.state / 'selection.json').write_text(json.dumps({
            'low_memory': True, 'packages': ['linux'],
            'repositories_sha256': hashlib.sha256(b'config').hexdigest()}))
        for key in ('STATE', 'DATA'):
            self.enterContext(patch.object(bootstrap, key, self.state))
        self.enterContext(patch.object(bootstrap, 'apply_defaults'))
        verify = self.enterContext(patch.object(bootstrap, 'target', return_value=target))
        return target, verify

    def test_low_memory_corrupt_download_cleans_cache_and_stops_before_pacstrap(self):
        target, _ = self.prepare_low_memory()

        def corrupt(argv):
            cache = argv[argv.index('--cachedir') + 1]
            (cache / self.filename).write_bytes(b'bad download')

        with patch.object(preflight, 'command', side_effect=corrupt), \
             patch.object(bootstrap, 'pacstrap') as pacstrap:
            with self.assertRaisesRegex(RuntimeError, 'differs'):
                bootstrap.run(None)
            pacstrap.assert_not_called()
        self.assertFalse(list(target.glob('.starch-packages-*')))

    def test_low_memory_preserves_resolution_and_downloads_only_on_verified_target(self):
        target, verify = self.prepare_low_memory()

        def download(argv):
            verify.assert_called_once()
            self.assertIn('-Sw', argv)
            self.assertNotIn('-Sy', argv)
            db = argv[argv.index('--dbpath') + 1]
            self.assertEqual((db / 'sync/core.db').read_bytes(), b'original database')
            cache = argv[argv.index('--cachedir') + 1]
            self.assertEqual(cache.parent, target)
            (cache / self.filename).write_bytes(self.payload)

        def install(root, config, packages):
            cache, = target.glob('.starch-packages-*')
            self.assertIn('Server = ' + cache.as_uri(), config.read_text())
            self.assertIn('SigLevel = Required DatabaseOptional', config.read_text())
            self.assertEqual((cache / self.filename).read_bytes(), self.payload)

        with patch.object(preflight, 'command', side_effect=download), \
             patch.object(bootstrap, 'pacstrap', side_effect=install) as pacstrap:
            bootstrap.run(None)
            pacstrap.assert_called_once()
        self.assertFalse(list(target.glob('.starch-packages-*')))
        self.assertFalse(self.cache.exists())

    def test_out_of_space_stops_before_download(self):
        with patch.object(preflight.shutil, 'disk_usage') as usage, patch.object(preflight, 'command') as download:
            usage.return_value.free = 1
            with self.assertRaisesRegex(RuntimeError, 'Insufficient live storage'):
                self.retain()
            download.assert_not_called()
