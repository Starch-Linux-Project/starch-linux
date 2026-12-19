"""Shared boundaries for Starch's small Calamares job modules.

Never import or execute this on behalf of a target inferred from the host.
Every mutating job requires the live marker and Calamares's mounted target.
"""
import html
import json
import os
from pathlib import Path
import re
import shutil
import signal
import stat
import subprocess
import time

DATA = Path('/usr/share/starch-installer')
STATE = Path('/run/starch-installer')
PACKAGE_CACHE = Path('/tmp/starch-installer-packages')
LOG = Path('/var/log/starch-installer.log')


def require_live():
    if os.geteuid() != 0 or not Path('/etc/starch-live').is_file():
        raise RuntimeError('The installer must run as root inside the Starch live ISO.')


class CommandInterrupted(RuntimeError):
    """The command or chroot wrapper reported termination by a signal."""


def command(argv, timeout=3600, *, umask=-1):
    """No shell expansion, and no password-bearing commands enter this log."""
    with LOG.open('a') as log:
        LOG.chmod(0o600)
        log.write('\n$ ' + ' '.join(map(str, argv)) + '\n')
        log.flush()
        proc = subprocess.Popen(list(map(str, argv)), stdout=log, stderr=subprocess.STDOUT,
                                stdin=subprocess.DEVNULL, start_new_session=True, umask=umask)
        try:
            status = proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, signal.SIGTERM)
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                os.killpg(proc.pid, signal.SIGKILL)
                proc.wait()
            raise RuntimeError(f'{argv[0]} timed out; its process group was stopped. See {LOG}.') from None
    if status < 0 or status in (129, 130, 137, 143):
        raise CommandInterrupted(f"{argv[0]} interrupted (exit {status}). See {LOG}.")
    if status:
        raise RuntimeError(f'{argv[0]} failed (exit {status}). See {LOG}.')


def output(argv):
    return subprocess.check_output(list(map(str, argv)), text=True, timeout=60).strip()


def read_manifest(path):
    packages = []
    for line in path.read_text().splitlines():
        name = line.split('#', 1)[0].strip()
        if not name:
            continue
        if not re.fullmatch(r'[a-z0-9][a-z0-9@+_.-]*', name) or name in packages:
            raise RuntimeError(f'Invalid or duplicate package name: {name!r}')
        packages.append(name)
    if not packages:
        raise RuntimeError('The installation package manifest is empty.')
    return packages


def microcode(cpuinfo):
    vendors = set(re.findall(r'^vendor_id\s*:\s*(\S+)', cpuinfo, re.M))
    if vendors == {'AuthenticAMD'}:
        return ['amd-ucode']
    if vendors == {'GenuineIntel'}:
        return ['intel-ucode']
    return []


def selected_disk_node(tree, selected):
    """Return selected from lsblk, merging repeats caused by N:M relationships."""
    matches = []
    def visit(node):
        if node.get('path') == selected:
            matches.append(node)
        for child in node.get('children') or []:
            visit(child)
    for root in tree.get('blockdevices') or []:
        visit(root)
    if not matches:
        raise RuntimeError('Could not identify the selected disk unambiguously.')
    identity = {(node.get('type'), node.get('size'), node.get('ro')) for node in matches}
    if len(identity) != 1:
        raise RuntimeError('The selected disk has inconsistent device information.')

    def merge(nodes):
        result = dict(nodes[0])
        result['mountpoints'] = list(dict.fromkeys(
            mountpoint for node in nodes for mountpoint in (node.get('mountpoints') or [])
        ))
        child_groups = {}
        for node in nodes:
            for child in node.get('children') or []:
                child_groups.setdefault(child.get('path'), []).append(child)
        if child_groups:
            if None in child_groups:
                raise RuntimeError('Could not identify all devices on the selected disk safely.')
            result['children'] = [merge(group) for group in child_groups.values()]
        else:
            result.pop('children', None)
        return result
    return merge(matches)


def check_disk_tree(tree, selected):
    """Reject mounted/busy targets; never unmount another disk to make room."""
    disk = selected_disk_node(tree, selected)
    if disk.get('type') != 'disk' or disk.get('ro') or int(disk.get('size', 0)) < 21 * 1024**3:
        raise RuntimeError('Select a writable whole disk with at least 21 GiB.')
    def visit(node):
        if any(node.get('mountpoints') or []):
            raise RuntimeError('The selected disk has mounted filesystems or active swap. Unmount it first.')
        if node.get('type') not in ('disk', 'part'):
            raise RuntimeError('The selected disk has active mapped devices. Deactivate them first.')
        for child in node.get('children', []):
            visit(child)
    visit(disk)


def deactivate_disk(tree, selected):
    """Make an explicitly selected erase target idle without touching other disks."""
    disk = selected_disk_node(tree, selected)
    if disk.get('type') != 'disk' or disk.get('ro') or int(disk.get('size', 0)) < 21 * 1024**3:
        raise RuntimeError('Select a writable whole disk with at least 21 GiB.')

    nodes = []
    def visit(node, depth=0):
        path = node.get('path')
        if not isinstance(path, str) or not path.startswith('/dev/'):
            raise RuntimeError('Could not identify all devices on the selected disk safely.')
        nodes.append((depth, node))
        for child in node.get('children', []):
            visit(child, depth + 1)
    visit(disk)

    # lsblk's forward tree repeats RAID/LVM holders beneath every backing
    # device. Inspect each consumer's inverse tree before changing anything;
    # the selected disk's forward tree alone omits the other backing disks.
    for _, node in nodes:
        if node.get('type') in ('disk', 'part'):
            continue
        backing = json.loads(output(['lsblk', '--json', '--tree', '--inverse', '--paths',
                                     '--output', 'PATH,TYPE', '--', node['path']]))
        disks = set()
        def collect_backing(item):
            if item.get('type') == 'disk':
                disks.add(item.get('path'))
            for child in item.get('children') or []:
                collect_backing(child)
        for item in backing.get('blockdevices') or []:
            collect_backing(item)
        if disks != {selected}:
            raise RuntimeError('The selected disk has shared or unidentified backing storage. '
                               'Deactivate it manually before installation.')

    mountpoints = []
    for _, node in nodes:
        for mountpoint in node.get('mountpoints') or []:
            if not mountpoint or mountpoint == '[SWAP]':
                continue
            if (mountpoint == '/' or mountpoint == '/boot' or
                    mountpoint.startswith(('/run/archiso', '/run/miso'))):
                raise RuntimeError('Refusing to erase the disk that contains the running live system.')
            mountpoints.append(mountpoint)

    # Tear down consumers before their backing devices, deepest mounts first.
    for mountpoint in sorted(set(mountpoints), key=lambda p: (p.count('/'), len(p)), reverse=True):
        command(['umount', '--', mountpoint], timeout=60)
    for _, node in sorted(nodes, reverse=True, key=lambda item: item[0]):
        path = node['path']
        if '[SWAP]' in (node.get('mountpoints') or []):
            command(['swapoff', '--', path], timeout=60)
        kind = node.get('type', '')
        if kind == 'crypt':
            command(['cryptsetup', 'close', path], timeout=60)
        elif kind == 'lvm':
            command(['lvchange', '-an', '--', path], timeout=60)
        elif kind.startswith('raid'):
            command(['mdadm', '--stop', path], timeout=60)
        elif kind in ('dm', 'mpath'):
            command(['dmsetup', 'remove', path], timeout=60)


def selected_disk(gs):
    disk = gs.value('starchTargetDisk')
    if not isinstance(disk, str) or not disk.startswith('/dev/'):
        raise RuntimeError('The selected erase-disk target is missing. No disks were changed.')
    disk = str(Path(disk).resolve())
    device = Path(disk).stat()
    if not stat.S_ISBLK(device.st_mode):
        raise RuntimeError('The selected target is not a block device.')
    sequence = gs.value('starchDiskSequence')
    diskseq = Path('/sys/dev/block') / f'{os.major(device.st_rdev)}:{os.minor(device.st_rdev)}' / 'diskseq'
    if not isinstance(sequence, str) or not sequence.isdecimal() or diskseq.read_text().strip() != sequence:
        raise RuntimeError('The selected disk was disconnected or replaced. Select the disk again.')
    return disk


def target(gs):
    require_live()
    value = gs.value('rootMountPoint')
    if not isinstance(value, str):
        raise RuntimeError('Calamares did not provide a mounted target.')
    root = Path(value)
    if root.parent != Path('/tmp') or not root.name.startswith('calamares-root-') or root.is_symlink():
        raise RuntimeError('Refusing an unexpected installation root.')
    if not root.is_mount() or root.resolve() == Path('/'):
        raise RuntimeError('The installation root is not a separate mounted filesystem.')
    state = json.loads((STATE / 'selection.json').read_text())
    from profiles import PROFILE, validate_selection
    validate_selection(gs)
    if state.get('profile') != PROFILE:
        raise RuntimeError('The installation profile changed after preflight.')
    disk = selected_disk(gs)
    if disk != state['disk']:
        raise RuntimeError('The selected disk changed after preflight.')
    partitions = gs.value('partitions') or []
    roots = [p for p in partitions if p.get('mountPoint') == '/']
    if len(roots) != 1 or roots[0].get('fs') != 'ext4':
        raise RuntimeError('Expected exactly one ext4 root partition.')
    root_device = roots[0]['device']
    parents = output(['lsblk', '-s', '-n', '-p', '-o', 'PATH', '--', root_device]).splitlines()
    if disk not in parents:
        raise RuntimeError('The root partition is not on the selected disk.')
    mounted = output(['findmnt', '-n', '-o', 'MAJ:MIN', '--mountpoint', root])
    expected = output(['lsblk', '-d', '-n', '-o', 'MAJ:MIN', '--', root_device])
    if mounted != expected:
        raise RuntimeError('The mounted root does not match the selected partition.')
    if gs.value('firmwareType') == 'efi':
        esps = [p for p in partitions if p.get('mountPoint') == '/boot/efi']
        if len(esps) != 1:
            raise RuntimeError(f'Expected one /boot/efi partition. Calamares reported {len(esps)}.')
        filesystem = str(esps[0].get('fs', '')).strip().lower()
        if filesystem not in ('fat32', 'vfat'):
            raise RuntimeError(f'Expected FAT32 at /boot/efi. Calamares reported {filesystem!r}.')
        parents = output(['lsblk', '-s', '-n', '-p', '-o', 'PATH', '--', esps[0]['device']]).splitlines()
        if disk not in parents or not (root / 'boot/efi').is_mount():
            raise RuntimeError('EFI partition is not mounted on the selected disk.')
        if output(['findmnt', '-n', '-o', 'MAJ:MIN', '--mountpoint', root / 'boot/efi']) != output(['lsblk', '-d', '-n', '-o', 'MAJ:MIN', '--', esps[0]['device']]):
            raise RuntimeError('Mounted EFI partition differs from the selected partition.')
        # Linux uses vfat for multiple FAT variants. Probe the verified device
        # directly so stale udev metadata cannot qualify a FAT16 filesystem.
        version = output(['blkid', '-p', '-s', 'VERSION', '-o', 'value', '--', esps[0]['device']])
        if version != 'FAT32':
            raise RuntimeError(f'Expected FAT32 at /boot/efi. blkid reported {version!r}.')
    else:
        boot = gs.value('bootLoader') or {}
        if boot.get('installPath') != disk:
            raise RuntimeError('The bootloader must install to the selected disk.')
        boots = [p for p in partitions if p.get('mountPoint') == '/boot']
        if len(boots) != 1 or str(boots[0].get('fs', '')).strip().lower() != 'fat32':
            raise RuntimeError('Expected one FAT32 BIOS /boot partition.')
        boot_device = boots[0]['device']
        parents = output(['lsblk', '-s', '-n', '-p', '-o', 'PATH', '--', boot_device]).splitlines()
        if disk not in parents or not (root / 'boot').is_mount():
            raise RuntimeError('BIOS /boot is not mounted on the selected disk.')
        if output(['findmnt', '-n', '-o', 'MAJ:MIN', '--mountpoint', root / 'boot']) != output(['lsblk', '-d', '-n', '-o', 'MAJ:MIN', '--', boot_device]):
            raise RuntimeError('Mounted BIOS /boot differs from the selected partition.')
    return root


def put(root, relative, content, mode=0o644):
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    # Package-owned symlinks (notably os-release) must not escape the target.
    if path.is_symlink():
        path.unlink()
    path.write_text(content)
    path.chmod(mode)


def chroot(root, *argv, timeout=3600):
    command(['arch-chroot', root, *argv], timeout=timeout)


def preserve_logs(root):
    dest = root / 'var/log/starch-installer'
    dest.mkdir(parents=True, exist_ok=True, mode=0o700)
    for source in (LOG, Path('/root/.cache/calamares/session.log')):
        if source.is_file():
            shutil.copyfile(source, dest / source.name)
            (dest / source.name).chmod(0o600)


def run_stage(name, gs, function):
    try:
        require_live()
        with LOG.open('a') as log:
            LOG.chmod(0o600)
            log.write(f'\n{time.strftime("%Y-%m-%dT%H:%M:%S%z")} {name}\n')
        function(gs)
    except Exception as error:
        with LOG.open('a') as log:
            log.write(f'FAILED: {error}\n')
        return (f'Starch: {name} failed', html.escape(str(error)) + '<br/>Installation did not complete. Log: /var/log/starch-installer.log')
    return None
