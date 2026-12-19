import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'scripts/installer'))
import runtime
import preflight
import bootstrap
import configure
import limine
from profiles import KERNEL
import validate


class InstallerSafety(unittest.TestCase):
    def test_pacstrap_retries_transient_mirror_failures(self):
        with tempfile.TemporaryDirectory() as directory, \
             patch.object(bootstrap, 'command', side_effect=[RuntimeError('mirror'), None]) as command, \
             patch.object(bootstrap, 'LOG', Path(directory) / 'installer.log'):
            bootstrap.pacstrap(Path(directory), Path('/pacman.conf'), ['base'])
        self.assertEqual(command.call_count, 2)
        for attempt in command.call_args_list:
            self.assertEqual(attempt.kwargs['umask'], 0o022)

    def test_installer_presentation_is_branded_and_erase_is_initial(self):
        branding = yaml.safe_load((ROOT / 'calamares/branding/starch/branding.desc').read_text())
        self.assertFalse(branding['welcomeStyleCalamares'])
        self.assertNotIn('test installer', branding['strings']['versionedName'].lower())
        self.assertEqual(branding['strings']['productUrl'], '')
        self.assertEqual(branding['strings']['supportUrl'], branding['strings']['productUrl'])
        logo = ROOT / 'calamares/branding/starch/starchlinux.png'
        self.assertEqual(branding['images']['productBanner'], logo.name)
        self.assertTrue(logo.is_file())
        png = logo.read_bytes()
        self.assertEqual(png[:8], b'\x89PNG\r\n\x1a\n')
        self.assertEqual((int.from_bytes(png[16:20]), int.from_bytes(png[20:24])), (64, 64))

        for name in ('welcome.html', 'slideshow.html'):
            content = (ROOT / 'calamares/branding/starch' / name).read_text()
            self.assertNotIn('@PRODUCT_URL@', content)
            self.assertNotIn('href=', content)
            self.assertIn('Starch Linux', content)
            self.assertNotIn('1.1', content)

        partition = yaml.safe_load((ROOT / 'calamares/modules/partition.conf').read_text())
        self.assertEqual(partition['initialPartitioningChoice'], 'erase')
        self.assertFalse(partition['allowManualPartitioning'])
        self.assertEqual(partition['userSwapChoices'], ['none'])

        presentation_patch = (ROOT / 'packages/calamares/0004-starch-installer-presentation.patch').read_text()
        self.assertIn('m_rightLayout->insertLayout( 2, m_drivesLayout )', presentation_patch)
        self.assertEqual(presentation_patch.count('setOpenExternalLinks( true )'), 2)
        requirements = yaml.safe_load((ROOT / 'calamares/modules/welcome.conf').read_text())['requirements']
        self.assertEqual(requirements['requiredRam'], 2)
        self.assertIn('ram', requirements['check'])
        self.assertNotIn('ram', requirements['required'])
        welcome = (ROOT / 'calamares/branding/starch/welcome.html').read_text()
        self.assertNotIn('low-memory', welcome.lower())
        self.assertNotIn('QCheckBox', presentation_patch)
        self.assertIn('const bool lowMemory = ram <= Calamares::GiBtoBytes( 2.0 );', presentation_patch)
        self.assertIn('insert( "starchLowMemory", lowMemory );', presentation_patch)
        page, checker = presentation_patch.split('diff --git a/src/modules/welcome/checker/', 1)
        self.assertNotIn('low-memory', page.lower())
        self.assertIn('double( availableRam ) > double( requiredRam )', checker)
        self.assertEqual(checker.count('Low-memory mode is active'), 1)
        self.assertIn('after erasing the disk', checker)

    def test_welcome_issues_wrap_to_viewport(self):
        patch = (ROOT / 'packages/calamares/0004-starch-installer-presentation.patch').read_text()
        additions = '\n'.join(line[1:] for line in patch.splitlines() if line.startswith('+'))
        self.assertIn('Qt::TextWordWrap', additions)
        self.assertIn('view->viewport()->width()', additions)
        self.assertIn('bounds.height()', additions)
        self.assertIn('setResizeMode( QListView::Adjust )', additions)
        self.assertIn('setHorizontalScrollBarPolicy( Qt::ScrollBarAlwaysOff )', additions)

    def test_machine_id_validation_rejects_invalid_and_unlinked_ids(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / 'etc').mkdir()
            (root / 'var/lib/dbus').mkdir(parents=True)
            link = root / 'var/lib/dbus/machine-id'
            link.symlink_to('/etc/machine-id')
            for value in ('', 'uninitialized', '0' * 32, 'not-a-machine-id'):
                (root / 'etc/machine-id').write_text(value)
                with self.assertRaises(RuntimeError):
                    validate.validate_machine_id(root)
            (root / 'etc/machine-id').write_text('123456789abcdef0123456789abcdef0\n')
            validate.validate_machine_id(root)
            link.unlink()
            link.write_text('123456789abcdef0123456789abcdef0\n')
            with self.assertRaises(RuntimeError):
                validate.validate_machine_id(root)

    def test_reused_disk_node_is_rejected(self):
        from types import SimpleNamespace
        import stat
        gs = SimpleNamespace(value={'starchTargetDisk': '/dev/sda', 'starchDiskSequence': '11'}.get)
        device = SimpleNamespace(st_mode=stat.S_IFBLK, st_rdev=runtime.os.makedev(8, 0))
        with patch.object(Path, 'resolve', return_value=Path('/dev/sda')), \
             patch.object(Path, 'stat', return_value=device), \
             patch.object(Path, 'read_text', side_effect=['11\n', '12\n']):
            self.assertEqual(runtime.selected_disk(gs), '/dev/sda')
            with self.assertRaisesRegex(RuntimeError, 'replaced'):
                runtime.selected_disk(gs)

    def test_manifest_rejects_options_shell_text_duplicates_and_empty(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / 'packages'
            for invalid in ('--root\n', 'base; touch /tmp/bad\n', 'base\nbase\n', '# empty\n'):
                p.write_text(invalid)
                with self.assertRaises(RuntimeError):
                    runtime.read_manifest(p)
            p.write_text('base\n# comment\nlinux-lts\n')
            self.assertEqual(runtime.read_manifest(p), ['base', 'linux-lts'])

    def test_microcode_is_vendor_based_and_unknown_is_empty(self):
        self.assertEqual(runtime.microcode('vendor_id : AuthenticAMD\n'), ['amd-ucode'])
        self.assertEqual(runtime.microcode('vendor_id : GenuineIntel\n'), ['intel-ucode'])
        self.assertEqual(runtime.microcode('model name : Intel-looking mystery\n'), [])

    def test_rejects_busy_readonly_small_and_mapped_disks(self):
        disk = {'path': '/dev/vda', 'type': 'disk', 'size': 32 * 1024**3, 'ro': False, 'mountpoints': [None]}
        runtime.check_disk_tree({'blockdevices': [disk]}, '/dev/vda')
        for changes in ({'ro': True}, {'size': 1024}, {'type': 'part'},
                        {'mountpoints': ['/run/archiso/bootmnt']},
                        {'children': [{'type': 'part', 'mountpoints': ['[SWAP]']}]},
                        {'children': [{'type': 'crypt', 'mountpoints': [None]}]}):
            with self.assertRaises(RuntimeError):
                runtime.check_disk_tree({'blockdevices': [dict(disk, **changes)]}, '/dev/vda')
        with self.assertRaises(RuntimeError):
            runtime.check_disk_tree({'blockdevices': [disk]}, '/dev/vdb')

    def test_deactivates_selected_disk_consumers_deepest_first(self):
        tree = {'blockdevices': [{
            'path': '/dev/nvme0n1', 'type': 'disk', 'size': 32 * 1024**3,
            'ro': False, 'mountpoints': [None], 'children': [{
                'path': '/dev/nvme0n1p2', 'type': 'part', 'mountpoints': ['[SWAP]', '/mnt/data'],
                'children': [{
                    'path': '/dev/mapper/old-root', 'type': 'crypt',
                    'mountpoints': ['/mnt/data/home']
                }]
            }]
        }]}
        calls = []
        backing = {'blockdevices': [{'path': '/dev/mapper/old-root', 'type': 'crypt',
                    'children': [{'path': '/dev/nvme0n1', 'type': 'disk'}]}]}
        with patch.object(runtime, 'command', side_effect=lambda argv, timeout=0: calls.append(argv)), \
             patch.object(runtime, 'output', return_value=json.dumps(backing)):
            runtime.deactivate_disk(tree, '/dev/nvme0n1')
        self.assertEqual(calls, [
            ['umount', '--', '/mnt/data/home'],
            ['umount', '--', '/mnt/data'],
            ['cryptsetup', 'close', '/dev/mapper/old-root'],
            ['swapoff', '--', '/dev/nvme0n1p2'],
        ])

    def test_never_deactivates_live_disk(self):
        disk = {'path': '/dev/sda', 'type': 'disk', 'size': 32 * 1024**3, 'ro': False,
                'mountpoints': [None], 'children': [
                    {'path': '/dev/sda1', 'type': 'part', 'mountpoints': ['/run/archiso/bootmnt']}
                ]}
        with patch.object(runtime, 'command') as command:
            with self.assertRaisesRegex(RuntimeError, 'running live system'):
                runtime.deactivate_disk({'blockdevices': [disk]}, '/dev/sda')
        command.assert_not_called()

    def test_selected_disk_may_be_one_of_multiple_lsblk_roots(self):
        selected = {'path': '/dev/nvme0n1', 'type': 'disk', 'size': 32 * 1024**3,
                    'ro': False, 'mountpoints': [None]}
        tree = {'blockdevices': [
            {'path': '/dev/mapper/holder', 'type': 'dm', 'mountpoints': [None]},
            selected,
        ]}
        with patch.object(runtime, 'command') as command:
            runtime.deactivate_disk(tree, '/dev/nvme0n1')
        command.assert_not_called()
        runtime.check_disk_tree(tree, '/dev/nvme0n1')

    def test_repeated_selected_disk_in_lsblk_tree_is_one_device(self):
        disk = {'path': '/dev/sda', 'type': 'disk', 'size': 32 * 1024**3,
                'ro': False, 'mountpoints': [None]}
        tree = {'blockdevices': [
            {'path': '/dev/mapper/path-a', 'type': 'mpath', 'mountpoints': [None],
             'children': [dict(disk)]},
            {'path': '/dev/mapper/path-b', 'type': 'mpath', 'mountpoints': [None],
             'children': [dict(disk)]},
        ]}
        self.assertEqual(runtime.selected_disk_node(tree, '/dev/sda')['path'], '/dev/sda')
        runtime.check_disk_tree(tree, '/dev/sda')

    def test_target_refuses_host_root_and_unmounted_directory(self):
        class GS:
            def value(self, _):
                return self.root
        gs = GS()
        with patch.object(runtime, 'require_live'):
            for value in ('/', '/home', '/tmp/calamares-root-does-not-exist', None):
                gs.root = value
                with self.assertRaises(RuntimeError):
                    runtime.target(gs)

    def test_keyring_failure_stops_before_disk_preparation(self):
        class GS:
            def value(self, name):
                return {'partitionChoices': {'install': 'erase', 'swap': 'none'}}.get(name)
        for failure in (RuntimeError('unit failed'), None):
            with patch.object(preflight, 'selected_disk', return_value='/dev/vda'), \
                 patch.object(preflight, 'command', side_effect=failure) as command, \
                 patch.object(Path, 'is_file', return_value=False), patch.object(preflight, 'output') as probe:
                with self.assertRaisesRegex(RuntimeError, 'pacman-init.service'):
                    preflight.run(GS())
                command.assert_called_once_with(['systemctl', 'start', 'pacman-init.service'], timeout=300)
                probe.assert_not_called()

    def test_failed_sync_stops_before_selection_is_saved(self):
        class GS:
            def value(self, name):
                return {'partitionChoices': {'install': 'erase', 'swap': 'none'}}.get(name)
        with tempfile.TemporaryDirectory() as d:
            state = Path(d)
            with patch.object(preflight, 'STATE', state), patch.object(preflight, 'selected_disk', return_value='/dev/vda'), \
                 patch.object(preflight, 'output', return_value=json.dumps({'blockdevices': []})), \
                 patch.object(preflight, 'deactivate_disk'), patch.object(preflight, 'check_disk_tree'), \
                 patch.object(preflight, 'read_manifest', return_value=['base']), \
                 patch.object(Path, 'is_file', return_value=True), \
                 patch.object(preflight, 'command', side_effect=[None, None, None, RuntimeError('network unavailable')]):
                with self.assertRaisesRegex(RuntimeError, 'network unavailable'):
                    preflight.run(GS())
            self.assertFalse((state / 'selection.json').exists())

    def test_checked_command_failure_propagates(self):
        with tempfile.TemporaryDirectory() as d, patch.object(runtime, 'LOG', Path(d) / 'log'):
            with self.assertRaises(RuntimeError):
                runtime.command([sys.executable, '-c', 'raise SystemExit(7)'])

    def test_preflight_selects_plymouth_only_for_bios(self):
        for firmware in ('bios', 'efi'):
            with self.subTest(firmware=firmware), tempfile.TemporaryDirectory() as d:
                class GS:
                    def value(self, name):
                        return {'firmwareType': firmware,
                                'partitionChoices': {'install': 'erase', 'swap': 'none'}}.get(name)
                state = Path(d)
                with patch.object(preflight, 'STATE', state), \
                     patch.object(preflight, 'DATA', ROOT / 'calamares'), \
                     patch.object(preflight, 'resolve_and_retain'), \
                     patch.object(preflight, 'selected_disk', return_value='/dev/vda'), \
                     patch.object(preflight, 'output', return_value='{}'), \
                     patch.object(preflight, 'deactivate_disk'), patch.object(preflight, 'check_disk_tree'), \
                     patch.object(preflight, 'read_manifest', return_value=['base']), \
                     patch.object(preflight, 'microcode', return_value=[]), \
                     patch.object(preflight, 'select_packages', return_value=['vulkan-intel']) as select, \
                     patch.object(Path, 'is_file', return_value=True), patch.object(preflight, 'command'):
                    preflight.run(GS())
                self.assertEqual(select.call_args.args[1:], (state, KERNEL))
                packages = json.loads((state / 'selection.json').read_text())['packages']
                self.assertEqual('plymouth' in packages, firmware == 'bios')
                self.assertIn('vulkan-intel', packages)

    def test_preflight_rejects_missing_standard_or_additional_lts_kernel_before_download(self):
        for names in (['linux-lts'], ['linux', 'linux-lts'], ['base']):
            with self.subTest(names=names):
                report = '\n'.join(f'core {name} 1 {name}.pkg.tar.zst 1 {"0" * 64}' for name in names)
                with patch.object(preflight, 'output', return_value=report), \
                     patch.object(preflight, 'retain_packages') as retain:
                    with self.assertRaisesRegex(RuntimeError, 'linux'):
                        preflight.resolve_and_retain(['pacman'], Path('/unused'), ['linux'])
                    retain.assert_not_called()

    def test_bios_splash_is_configured_before_initramfs_generation(self):
        class GS:
            def value(self, name):
                return {'firmwareType': 'bios'}.get(name)

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / 'etc').mkdir()
            (root / 'etc/fstab').write_text('UUID=test-root / ext4 defaults 0 1\n')
            (root / 'usr/share/limine').mkdir(parents=True)
            (root / 'usr/share/limine/limine-bios.sys').write_bytes(b'limine')
            (root / 'etc/mkinitcpio.conf').write_text('MODULES=()\nHOOKS=(base)\n')
            with patch.object(configure, 'target', return_value=root), patch.object(configure, 'chroot') as chroot, patch.object(configure.cosmic, 'configure'):
                configure.run(GS())
            calls = [c.args[1:] for c in chroot.call_args_list]
            self.assertLess(calls.index(('plymouth-set-default-theme', 'starch')),
                            calls.index(('mkinitcpio', '-P')))
            self.assertFalse((root / 'etc/mkinitcpio.conf.d/10-starch.conf').exists())
            hooks = (root / 'etc/mkinitcpio.conf').read_text().split()
            self.assertIn('MODULES=()', hooks)
            self.assertLess(hooks.index('systemd'), hooks.index('plymouth'))
            self.assertLess(hooks.index('kms'), hooks.index('plymouth'))
            disk = {'blockdevices': [{'children': [{'partn': 1,
                    'parttype': '21686148-6449-6e6f-744e-656564454649'}]}]}
            with patch.object(limine, 'target', return_value=root), \
                 patch.object(limine, 'selected_disk', return_value='/dev/vda'), \
                 patch.object(limine, 'output', return_value=json.dumps(disk)), \
                 patch.object(limine, 'chroot'):
                limine.run(GS())
            config = (root / 'boot/limine/limine.conf').read_text()
            self.assertIn('cmdline: root=UUID=test-root rw rootfstype=ext4 quiet splash', config)
            self.assertIn('/Starch Linux', config.splitlines())
            self.assertIn('    path: boot():/vmlinuz-linux', config.splitlines())
            self.assertIn('module_path: boot():/initramfs-linux.img', config)

    def test_pipeline_checks_before_partition_and_success(self):
        settings = yaml.safe_load((ROOT / 'calamares/settings.conf').read_text())
        jobs = settings['sequence'][1]['exec']
        self.assertLess(jobs.index('starch-preflight'), jobs.index('partition'))
        self.assertLess(jobs.index('mount'), jobs.index('starch-bootstrap'))
        self.assertNotIn('bootloader', jobs)
        self.assertLess(jobs.index('starch-configure'), jobs.index('starch-limine'))
        self.assertLess(jobs.index('starch-limine'), jobs.index('starch-validate'))
        self.assertEqual(jobs[-1], 'umount')
        self.assertNotIn('unpackfs', jobs)
        self.assertTrue(settings['prompt-install'])
        packages = runtime.read_manifest(ROOT / 'manifests/minimal-packages.txt')
        self.assertIn('linux', packages)
        self.assertIn('limine', packages)
        self.assertIn('fuse2', packages)
        self.assertTrue({'nano', 'btop'} <= set(packages))
        self.assertIn('cosmic-osk', packages)
        self.assertNotIn('qt6-virtualkeyboard', packages)
        self.assertTrue({'base-devel', 'qt6-base', 'cmake', 'jxrlib', 'libavif', 'libheif', 'nftables'}.issubset(packages))
        self.assertNotIn('grub', packages)
        self.assertFalse({'linux-lts', 'linux-headers', 'calamares', 'archinstall', 'mkinitcpio-archiso', 'plasma-x11-session'} & set(packages))

    def test_limine_configuration_chainloads_installed_kernel(self):
        uuid = '12345678-1234-1234-1234-123456789abc'
        self.assertEqual(limine.root_uuid(f'UUID={uuid} / ext4 rw,relatime 0 1\n'), uuid)
        config = limine.configuration(uuid)
        self.assertIn('/Starch Linux', config.splitlines())
        self.assertIn('protocol: efi', config)
        self.assertIn('path: boot():/EFI/Linux/starch-linux.efi', config)
        self.assertNotIn('vmlinuz-linux', config)
        with self.assertRaises(RuntimeError):
            limine.root_uuid('UUID=ESP /boot/efi vfat defaults 0 2\n')

    def test_uefi_configuration_builds_a_uki_on_the_esp(self):
        class GS:
            def value(self, name):
                return {'firmwareType': 'efi'}.get(name)

        uuid = '12345678-1234-1234-1234-123456789abc'
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / 'etc').mkdir()
            (root / 'etc/fstab').write_text(f'UUID={uuid} / ext4 defaults 0 1\n')
            (root / 'etc/mkinitcpio.conf').write_text('HOOKS=(base)\n')
            with patch.object(configure, 'target', return_value=root), patch.object(configure, 'chroot'), patch.object(configure.cosmic, 'configure'):
                configure.run(GS())
            self.assertEqual((root / 'etc/kernel/cmdline').read_text(),
                             f'root=UUID={uuid} rw rootfstype=ext4\n')
            preset = (root / 'etc/mkinitcpio.d/linux.preset').read_text()
            self.assertIn('ALL_kver="/boot/vmlinuz-linux"', preset.splitlines())
            self.assertIn('default_uki="/boot/efi/EFI/Linux/starch-linux.efi"', preset)
            self.assertTrue((root / 'boot/efi/EFI/Linux').is_dir())

    def test_limine_installs_uki_and_registers_efi_entry(self):
        class GS:
            values = {
                'firmwareType': 'efi',
                'partitions': [{'mountPoint': '/boot/efi', 'device': '/dev/vda1'}],
            }

            def value(self, name):
                return self.values.get(name)

            def insert(self, name, value):
                self.values[name] = value

        uuid = '12345678-1234-1234-1234-123456789abc'
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / 'usr/share/limine').mkdir(parents=True)
            (root / 'usr/share/limine/BOOTX64.EFI').write_bytes(b'limine')
            (root / 'boot/efi/EFI/Linux').mkdir(parents=True)
            (root / 'boot/efi/EFI/Linux/starch-linux.efi').write_bytes(b'uki')
            (root / 'etc').mkdir()
            (root / 'etc/fstab').write_text(f'UUID={uuid} / ext4 defaults 0 1\n')
            self.seed_mkinitcpio_hooks(root)
            (root / 'var/log/starch-installer').mkdir(parents=True)
            with patch.object(limine, 'target', return_value=root), \
                 patch.object(limine, 'selected_disk', return_value='/dev/vda'), \
                 patch.object(limine, 'output', return_value='1'), \
                 patch.object(limine, 'chroot') as chroot:
                limine.run(GS())
            self.assertEqual((root / 'boot/efi/EFI/Limine/BOOTX64.EFI').read_bytes(), b'limine')
            self.assertEqual((root / 'boot/efi/EFI/BOOT/BOOTX64.EFI').read_bytes(), b'limine')
            self.assertIn('EFI/Linux/starch-linux.efi',
                          (root / 'boot/efi/EFI/Limine/limine.conf').read_text())
            self.assertEqual((root / 'boot/efi/EFI/BOOT/limine.conf').read_bytes(),
                             (root / 'boot/efi/EFI/Limine/limine.conf').read_bytes())
            self.assertTrue((root / 'etc/pacman.d/hooks/99-starch-limine.hook').is_file())
            chroot.assert_any_call(
                root, 'efibootmgr', '--create', '--disk', '/dev/vda', '--part', '1',
                '--label', 'Starch Linux', '--loader', r'\EFI\Limine\BOOTX64.EFI')
            def no_nvram(root, command, *args):
                if command == 'efibootmgr':
                    raise RuntimeError('firmware variable store full')
            with patch.object(limine, 'target', return_value=root), \
                 patch.object(limine, 'selected_disk', return_value='/dev/vda'), \
                 patch.object(limine, 'output', return_value='1'), patch.object(limine, 'chroot', no_nvram):
                limine.run(GS())
                self.assertIn(r'\EFI\BOOT\BOOTX64.EFI', GS.values.pop('starchFirmwareWarning'))
                self.assertIn('store full', (root / 'var/log/starch-installer/firmware-warning.txt').read_text())
                with patch.object(limine.shutil, 'copyfile', side_effect=OSError('failed loader copy')):
                    with self.assertRaisesRegex(OSError, 'failed loader copy'):
                        limine.run(GS())
                self.assertNotIn('starchFirmwareWarning', GS.values)

    @staticmethod
    def seed_mkinitcpio_hooks(root):
        directory = root / 'usr/share/libalpm/hooks'
        directory.mkdir(parents=True)
        for operation, filename in [('Remove', '60-mkinitcpio-remove'), ('Upgrade', '90-mkinitcpio-install')]:
            (directory / (filename + '.hook')).write_text(
                f'[Trigger]\nType = Path\nOperation = {operation}\nTarget = usr/lib/modules/*/vmlinuz\n\n[Action]\n')

    def test_standard_kernel_passes_final_validation_and_prohibited_packages_fail(self):
        for firmware in ('bios', 'efi'):
            with self.subTest(firmware=firmware), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                home = root / 'home/test'
                home.mkdir(parents=True)
                user = home.stat()
                boot_mount = '/boot/efi' if firmware == 'efi' else '/boot'
                files = {
                    'etc/machine-id': 'abcd' * 8,
                    'etc/passwd': (f'root:x:0:0::/root:/usr/bin/bash\n'
                                   f'test:x:{user.st_uid}:{user.st_gid}::/home/test:/usr/bin/fish\n'),
                    'etc/shadow': 'root:!:\ntest:hash:\n',
                    'etc/locale.conf': 'LANG=en_US.UTF-8\n',
                    'etc/hostname': 'starch',
                    'etc/sudoers.d/10-installer': '%wheel ALL=(ALL) ALL',
                    'etc/fstab': f'UUID=root / ext4 defaults 0 1\nUUID=boot {boot_mount} vfat defaults 0 2\n',
                    'boot/vmlinuz-linux': 'kernel',
                    'usr/share/wayland-sessions/cosmic.desktop': 'session',
                    'usr/local/bin/linux-update-utility.AppImage': 'app',
                    'usr/share/icons/hicolor/scalable/apps/linux-update-utility.svg': 'icon',
                    'usr/share/applications/linux-update-utility.desktop': 'desktop',
                }
                if firmware == 'efi':
                    files['boot/efi/EFI/Linux/starch-linux.efi'] = 'uki'
                    files['usr/share/limine/BOOTX64.EFI'] = 'loader'
                    for location in ('Limine', 'BOOT'):
                        files[f'boot/efi/EFI/{location}/BOOTX64.EFI'] = 'loader'
                        files[f'boot/efi/EFI/{location}/limine.conf'] = limine.configuration('root')
                else:
                    files.update({
                        'boot/initramfs-linux.img': 'initramfs',
                        'boot/limine/limine-bios.sys': 'loader',
                        'boot/limine/limine.conf': ('path: boot():/vmlinuz-linux\n'
                                                    'module_path: boot():/initramfs-linux.img\n'),
                    })
                packages = ['linux', *validate.COSMIC_PACKAGES]
                logs = 'var/log/starch-installer/'
                files[logs + 'requested-packages.txt'] = '\n'.join(packages)
                files[logs + 'resolved-packages.txt'] = '\n'.join(f'extra {name} 1' for name in packages)
                for relative, contents in files.items():
                    path = root / relative
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_text(contents)
                    path.chmod(0o644)
                (root / 'usr/local/bin/linux-update-utility.AppImage').chmod(0o755)
                (root / 'var/lib/dbus').mkdir(parents=True)
                (root / 'var/lib/dbus/machine-id').symlink_to('/etc/machine-id')
                (root / 'etc/localtime').symlink_to('/usr/share/zoneinfo/UTC')
                cases = [(None, None), ('calamares', 'packages'), ('linux-lts', 'linux-lts')]
                if firmware == 'bios':
                    cases.append((None, 'Limine BIOS'))
                for extra, expected_error in cases:
                    with self.subTest(extra=extra, expected_error=expected_error):
                        if expected_error == 'Limine BIOS':
                            menu = root / 'boot/limine/limine.conf'
                            menu.write_text(menu.read_text().replace('/vmlinuz-linux', '/vmlinuz-linux-lts'))
                        values = {'username': 'test', 'firmwareType': firmware}
                        gs = SimpleNamespace(value=values.get, insert=values.__setitem__)
                        versions = '\n'.join(f'{name} 1' for name in packages + ([extra] if extra else []))
                        outputs = ['en_US.utf8']
                        if firmware == 'efi':
                            outputs.append('1 .linux 00000001 x\n2 .initrd 00000001 x\n3 .cmdline 00000001 x')
                        outputs.append(versions)
                        with patch.object(validate, 'target', return_value=root), \
                             patch.object(validate, 'chroot'), patch.object(validate.cosmic, 'validate'), \
                             patch.object(validate, 'preserve_logs'), \
                             patch.object(validate, 'output', side_effect=outputs):
                            if expected_error:
                                with self.assertRaisesRegex(RuntimeError, expected_error):
                                    validate.run(gs)
                                self.assertNotIn('starchEssentialComplete', values)
                            else:
                                validate.run(gs)
                                self.assertTrue(values['starchEssentialComplete'])

    def test_maintenance_hooks_for_both_firmware_modes(self):
        for mode in ('efi', 'bios'):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as d:
                root = Path(d)
                self.seed_mkinitcpio_hooks(root)
                with patch.object(limine, 'chroot') as chroot:
                    limine.install_maintenance(root, mode)
                chroot.assert_called_once_with(root, '/usr/local/lib/starch/update-limine', '--setup', mode)
                script = root / 'usr/local/lib/starch/update-limine'
                self.assertEqual(script.read_bytes(), (ROOT / 'scripts/installer/limine_update.py').read_bytes())
                self.assertEqual(script.stat().st_mode & 0o777, 0o755)
                hooks = root / 'etc/pacman.d/hooks'
                pre = (hooks / '05-starch-limine-check.hook').read_text()
                self.assertIn('When = PreTransaction', pre)
                self.assertIn('AbortOnFail', pre)
                self.assertEqual('usr/lib/modules/*/vmlinuz' in pre, mode == 'efi')
                self.assertIn('update-limine --check', pre)
                post = (hooks / '99-starch-limine.hook').read_text()
                self.assertIn('When = PostTransaction', post)
                self.assertNotIn('AbortOnFail', post)

    def test_staged_overlay_excludes_live_credentials_and_services(self):
        spec = importlib.util.spec_from_file_location('stage', ROOT / 'scripts/build/stage-installer.py')
        stage = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(stage)
        import shutil
        with tempfile.TemporaryDirectory() as d:
            profile = Path(d) / 'profile'
            shutil.copytree(ROOT / 'archiso/profile', profile, symlinks=True)
            stage.stage(profile)
            overlay = profile / 'airootfs/usr/share/starch-installer/target-overlay'
            units = overlay / 'etc/systemd/system'
            self.assertEqual([p.relative_to(units).as_posix() for p in units.rglob('*') if p.is_file() or p.is_symlink()],
                             ['nftables.service.d/10-starch.conf'])
            for path in ('etc/passwd', 'etc/shadow', 'etc/sudoers.d/10-starch-live', 'etc/starch-live',
                         'etc/NetworkManager', 'home/liveuser',
                         'etc/systemd/sleep.conf.d', 'etc/skel/.config/kscreenlockerrc',
                         'etc/skel/.config/powerdevilrc'):
                self.assertFalse((overlay / path).exists(), path)
            self.assertEqual((overlay / 'usr/share/starch/fastfetch-text').read_bytes(), (ROOT / 'fastfetch-text').read_bytes())
            self.assertEqual((overlay / 'etc/nftables.conf').read_text(),
                             (ROOT / 'archiso/profile/airootfs/etc/nftables.conf').read_text())
            theme = overlay / 'usr/share/plymouth/themes/starch'
            self.assertEqual((theme / 'logo.png').read_bytes(),
                             (ROOT / 'calamares/branding/starch/starchlinux.png').read_bytes())
            self.assertTrue((theme / 'starch.plymouth').is_file())
            self.assertTrue((theme / 'starch.script').is_file())

    def test_linux_update_utility_is_staged_for_live_and_installed_systems(self):
        spec = importlib.util.spec_from_file_location('stage_luu', ROOT / 'scripts/build/stage-installer.py')
        stage = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(stage)
        with tempfile.TemporaryDirectory() as d:
            temporary = Path(d)
            fs = temporary / 'airootfs'
            inputs = temporary / 'inputs'
            inputs.mkdir()
            (inputs / 'arbitrary-name.AppImage').write_bytes(b'appimage fixture')
            (inputs / 'arbitrary-name.svg').write_text('<svg/>\n')
            stage.stage_luu(fs, inputs)
            expected_desktop = (ROOT / 'packages/linux-update-utility/linux-update-utility.desktop').read_text()
            for root in (fs, fs / 'usr/share/starch-installer/target-overlay'):
                appimage = root / 'usr/local/bin/linux-update-utility.AppImage'
                icon = root / 'usr/share/icons/hicolor/scalable/apps/linux-update-utility.svg'
                desktop = root / 'usr/share/applications/linux-update-utility.desktop'
                self.assertEqual(appimage.read_bytes(), b'appimage fixture')
                self.assertEqual(icon.read_text(), '<svg/>\n')
                self.assertEqual(desktop.read_text(), expected_desktop)
                self.assertEqual(appimage.stat().st_mode & 0o777, 0o755)
                self.assertEqual(icon.stat().st_mode & 0o777, 0o644)
                self.assertEqual(desktop.stat().st_mode & 0o777, 0o644)

    def test_wallpapers_are_packaged_for_live_and_installed_systems(self):
        spec = importlib.util.spec_from_file_location('stage_wallpapers', ROOT / 'scripts/build/stage-installer.py')
        stage = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(stage)
        with tempfile.TemporaryDirectory() as d:
            temporary = Path(d)
            fs = temporary / 'airootfs'
            inputs = temporary / 'wallpapers'
            (inputs / 'landscapes').mkdir(parents=True)
            (inputs / 'landscapes/Starch_Night.PNG').write_bytes(b'png fixture')
            (inputs / 'notes.txt').write_text('not a wallpaper')
            stage.stage_wallpapers(fs, inputs)
            overlay = fs / 'usr/share/starch-installer/target-overlay'
            backgrounds = list((overlay / 'usr/share/backgrounds/starch').iterdir())
            self.assertEqual(len(backgrounds), 1)
            self.assertEqual(backgrounds[0].read_bytes(), b'png fixture')
            self.assertFalse(list((fs / 'usr/share/starch-installer/desktop-overlays').rglob('all')))

    def test_cosmic_default_uses_selected_wallpaper(self):
        spec = importlib.util.spec_from_file_location('stage_wallpapers', ROOT / 'scripts/build/stage-installer.py')
        stage = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(stage)
        with tempfile.TemporaryDirectory() as d:
            temporary = Path(d)
            fs = temporary / 'airootfs'
            inputs = temporary / 'wallpapers'
            inputs.mkdir()
            (inputs / 'default.txt').write_text('chosen.jpg\n')
            (inputs / 'chosen.jpg').write_bytes(b'selected fixture')
            stage.stage_wallpapers(fs, inputs)
            backgrounds = fs / 'usr/share/starch-installer/target-overlay/usr/share/backgrounds/starch'
            default, = backgrounds.glob('chosen-*.jpg')
            self.assertEqual(default.read_bytes(), b'selected fixture')
            selection = (fs / 'usr/share/starch-installer/desktop-overlays/cosmic'
                         / 'etc/skel/.config/cosmic/com.system76.CosmicBackground/v1/all')
            self.assertIn(f'Path("/usr/share/backgrounds/starch/{default.name}")', selection.read_text())
            (inputs / 'default.txt').write_text('missing.jpg\n')
            stage.stage_wallpapers(fs, inputs)
            self.assertFalse(selection.exists())
