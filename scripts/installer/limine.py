"""Install Limine as the sole installed-system bootloader."""
from pathlib import Path
import json
import re
import shutil

from runtime import chroot, output, selected_disk, target
from profiles import KERNEL
from limine_update import digest


def root_uuid(fstab):
    match = re.search(r'^UUID=(\S+)\s+/\s+ext4\s', fstab, re.M)
    if not match:
        raise RuntimeError('Could not find the installed ext4 root UUID.')
    return match.group(1)


def configuration(_uuid, kernel=KERNEL):
    return (
        'timeout: 5\n'
        'default_entry: 1\n'
        'interface_branding: Starch Linux\n'
        '\n'
        '/Starch Linux\n'
        '    protocol: efi\n'
        f'    path: boot():/EFI/Linux/starch-{kernel}.efi\n'
    )


def install_maintenance(root, mode):
    updater = root / 'usr/local/lib/starch/update-limine'
    updater.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(Path(__file__).with_name('limine_update.py'), updater)
    updater.chmod(0o755)
    chroot(root, '/usr/local/lib/starch/update-limine', '--setup', mode)
    hooks = root / 'etc/pacman.d/hooks'
    hooks.mkdir(parents=True, exist_ok=True)
    trigger = '[Trigger]\nOperation = Install\nOperation = Upgrade\nType = Package\nTarget = limine\n\n'
    for name, when, args in (('05-starch-limine-check', 'PreTransaction', ' --check'),
                             ('99-starch-limine', 'PostTransaction', '')):
        triggers = trigger
        if mode == 'efi' and when == 'PreTransaction':
            # Cover the kernel, firmware, and other paths watched by this
            # target's packaged mkinitcpio hooks, including kernel removal.
            for hook in ('60-mkinitcpio-remove.hook', '90-mkinitcpio-install.hook'):
                contents = (root / 'usr/share/libalpm/hooks' / hook).read_text()
                section, action, _ = contents.partition('[Action]')
                if not action or '[Trigger]' not in section:
                    raise RuntimeError(f'Cannot read mkinitcpio triggers in {hook}')
                triggers += section
        (hooks / (name + '.hook')).write_text(
            triggers + '[Action]\nDescription = Checking/deploying the Starch Limine loader...\n'
            + f'When = {when}\nExec = /usr/local/lib/starch/update-limine{args}\n'
            + ('AbortOnFail\n' if when == 'PreTransaction' else ''))


def run(gs):
    root = target(gs)
    kernel = KERNEL
    disk = selected_disk(gs)
    uuid = root_uuid((root / 'etc/fstab').read_text())
    if gs.value('firmwareType') == 'efi':
        esp = root / 'boot/efi'
        source = root / 'usr/share/limine/BOOTX64.EFI'
        uki = esp / f'EFI/Linux/starch-{kernel}.efi'
        if not source.is_file() or not uki.is_file() or not source.stat().st_size or not uki.stat().st_size:
            raise RuntimeError('The Limine EFI executable or Starch UKI is missing.')
        for relative in ('EFI/Limine', 'EFI/BOOT'):
            loader = esp / relative
            loader.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, loader / 'BOOTX64.EFI')
        config = configuration(uuid, kernel)
        (esp / 'EFI/Limine/limine.conf').write_text(config)
        (esp / 'EFI/BOOT/limine.conf').write_text(config)

        install_maintenance(root, 'efi')
        source_hash = digest(source)
        for location in ('Limine', 'BOOT'):
            directory = esp / 'EFI' / location
            if digest(directory / 'BOOTX64.EFI') != source_hash or (directory / 'limine.conf').read_text() != config:
                raise RuntimeError(f'Invalid installed EFI loader or configuration in {directory}')
        # Only a fresh erase installation establishes fallback ownership.
        state = root / 'etc/starch/limine-fallback.sha256'
        state.parent.mkdir(parents=True, exist_ok=True)
        state.write_text(source_hash + '\n')

        partitions = gs.value('partitions') or []
        esps = [p for p in partitions if p.get('mountPoint') == '/boot/efi']
        if len(esps) != 1:
            raise RuntimeError('Could not identify the EFI system partition.')
        part_number = output(['lsblk', '-d', '-n', '-o', 'PARTN', '--', esps[0]['device']])
        if not part_number.isdigit():
            raise RuntimeError('Could not identify the EFI system partition number.')
        try:
            chroot(root, 'efibootmgr', '--create', '--disk', disk, '--part', part_number,
                   '--label', 'Starch Linux', '--loader', r'\EFI\Limine\BOOTX64.EFI')
        except RuntimeError as error:
            warning = (f'Could not register Starch in the firmware boot menu ({error}). '
                       r'Select the installed disk or the fallback file \EFI\BOOT\BOOTX64.EFI in firmware.')
            gs.insert('starchFirmwareWarning', warning)
            (root / 'var/log/starch-installer/firmware-warning.txt').write_text(warning + '\n')
        return

    tree = json.loads(output(['lsblk', '--json', '--tree', '-o', 'PATH,PARTN,PARTTYPE', '--', disk]))
    bios_guid = '21686148-6449-6e6f-744e-656564454649'
    partitions = (tree.get('blockdevices') or [{}])[0].get('children') or []
    bios = [p for p in partitions if str(p.get('parttype', '')).lower() == bios_guid]
    if len(bios) != 1 or not str(bios[0].get('partn', '')).isdigit():
        raise RuntimeError('Could not identify the BIOS boot partition.')
    loader = root / 'boot/limine'
    loader.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(root / 'usr/share/limine/limine-bios.sys', loader / 'limine-bios.sys')
    options = 'quiet splash'
    (loader / 'limine.conf').write_text(
        'timeout: 5\ndefault_entry: 1\ninterface_branding: Starch Linux\n\n'
        '/Starch Linux\n    protocol: linux\n'
        f'    path: boot():/vmlinuz-{kernel}\n'
        f'    module_path: boot():/initramfs-{kernel}.img\n'
        f'    cmdline: root=UUID={uuid} rw rootfstype=ext4 {options}\n')
    chroot(root, 'limine', 'bios-install', disk, str(bios[0]['partn']))

    install_maintenance(root, 'bios')
