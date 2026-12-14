import json
import hashlib
import os
from pathlib import Path
import shutil
import tempfile
from graphics import select_packages
from profiles import KERNEL, PROFILE, validate_selection, check_cosmic_closure
from runtime import DATA, PACKAGE_CACHE, STATE, check_disk_tree, command, deactivate_disk, microcode, output, read_manifest, selected_disk


def retain_packages(args, db, packages, archives, *, target_cache=None):
    """Build the same verified local repository on live storage or the mounted target."""
    cache = PACKAGE_CACHE if target_cache is None else target_cache
    cache.mkdir(mode=0o700, exist_ok=True)
    info = cache.lstat()
    if not cache.is_dir() or cache.is_symlink() or info.st_uid != os.geteuid() or info.st_mode & 0o077:
        raise RuntimeError('Expected a private root-owned installer cache.')
    # A cancelled run may have left older packages (or partial downloads).
    # Keep only complete, still-requested names. Pacman verifies reused bytes.
    for existing in cache.iterdir():
        if existing.name not in archives or existing.stat().st_size != archives[existing.name][0]:
            existing.unlink()
    missing_bytes = sum(size for name, (size, _) in archives.items() if not (cache / name).exists())
    free = shutil.disk_usage(cache).free
    if output(['findmnt', '-n', '-o', 'FSTYPE', '--target', cache]) == 'tmpfs':
        available = next(line.split()[1] for line in Path('/proc/meminfo').read_text().splitlines()
                         if line.startswith('MemAvailable:'))
        free = min(free, int(available) * 1024)
    if missing_bytes + 256 * 1024**2 > free:
        if target_cache is not None:
            raise RuntimeError('Insufficient space on the target for the low-memory package cache.')
        raise RuntimeError(f'Insufficient live storage to retain the signed installation packages '
                           f'({missing_bytes // 1024**2} MiB to download). The disk has not been erased. '
                           'Restart the installer and select Low-memory mode on Welcome.')
    for attempt in range(3):
        try:
            command([*args, '--cachedir', cache, '-Sw', '--noconfirm', '--', *packages])
            break
        except RuntimeError:
            if attempt == 2:
                raise
    for name, (_, checksum) in archives.items():
        with (cache / name).open('rb') as package:
            if hashlib.file_digest(package, 'sha256').hexdigest() != checksum:
                (cache / name).unlink()
                raise RuntimeError(f'Downloaded package differs from the resolved Arch database: {name}')
    # Keep the original repo names/order and database signatures. With only
    # file:// servers, pacstrap cannot drift to a newer mirror transaction.
    for metadata in (db / 'sync').iterdir():
        if metadata.name.endswith(('.db', '.db.sig')):
            shutil.copyfile(metadata, cache / metadata.name)
    repositories = output(['pacman-conf', '--config', DATA / 'pacman.conf', '--repo-list']).splitlines()
    config = '[options]\nArchitecture = auto\nSigLevel = Required DatabaseOptional\n'
    for repo in repositories:
        if not (cache / (repo + '.db')).is_file():
            raise RuntimeError(f'Missing retained repository: {repo}')
        config += f'\n[{repo}]\nServer = {cache.as_uri()}\n'
    (STATE / 'retained-pacman.conf').write_text(config)


def resolve_and_retain(args, db, packages, *, low_memory=False):
    report = output([*args, '-Sp', '--noconfirm', '--print-format', '%r %n %v %f %s %h', '--', *packages])
    resolved = []
    names = set()
    archives = {}
    for line in report.splitlines():
        repo, name, version, filename, size, digest = line.split()
        if Path(filename).name != filename or filename in ('.', '..') or len(digest) != 64:
            raise RuntimeError(f'Invalid Arch package metadata for {name}.')
        resolved.append(f'{repo} {name} {version}')
        names.add(name)
        archives[filename] = (int(size), digest)
    if KERNEL not in names or 'linux-lts' in names:
        raise RuntimeError(f'Target package transaction must include {KERNEL} and exclude linux-lts.')
    resolved = '\n'.join(resolved)
    check_cosmic_closure(resolved)
    if low_memory:
        # Preserve the exact sync databases, without keeping the compressed
        # packages in RAM. Bootstrap uses -Sw against these without another -Sy.
        pinned = STATE / 'low-memory-db'
        if pinned.exists():
            shutil.rmtree(pinned)
        pinned.mkdir(mode=0o700)
        (pinned / 'local').mkdir()
        (db / 'sync').rename(pinned / 'sync')
        (pinned / 'archives.json').write_text(json.dumps(archives))
    else:
        retain_packages(args, db, packages, archives)
    (STATE / 'cosmic-resolved-packages.txt').write_text(resolved + '\n')


def run(gs):
    validate_selection(gs)
    if gs.value('partitionChoices') != {'install': 'erase', 'swap': 'none'}:
        raise RuntimeError('Only erase-disk installation without disk swap is supported.')
    disk = selected_disk(gs)
    # Archiso starts this oneshot asynchronously at boot. A blocking start
    # joins the existing job and waits for both --init and --populate.
    try:
        command(['systemctl', 'start', 'pacman-init.service'], timeout=300)
    except RuntimeError as error:
        raise RuntimeError(f'Live keyring initialization failed. Check journalctl -b -u pacman-init.service. {error}') from error
    if not Path('/etc/pacman.d/gnupg/pubring.gpg').is_file():
        raise RuntimeError('pacman-init.service completed without creating the live Arch signing keyring.')
    command(['udevadm', 'settle'], timeout=30)
    tree = json.loads(output(['lsblk', '--json', '--tree', '--bytes', '--paths', '--output',
                              'PATH,TYPE,SIZE,RO,MOUNTPOINTS', '--', disk]))
    selected_disk(gs)
    deactivate_disk(tree, disk)
    command(['udevadm', 'settle'], timeout=30)
    tree = json.loads(output(['lsblk', '--json', '--tree', '--bytes', '--paths', '--output',
                              'PATH,TYPE,SIZE,RO,MOUNTPOINTS', '--', disk]))
    check_disk_tree(tree, disk)
    STATE.mkdir(mode=0o700, exist_ok=True)
    (STATE / 'selection.json').unlink(missing_ok=True)
    packages = read_manifest(DATA / 'minimal-packages.txt') + microcode(Path('/proc/cpuinfo').read_text())
    # BIOS cannot display the EFI stub's embedded splash.
    if gs.value('firmwareType') != 'efi' and 'plymouth' not in packages:
        packages.append('plymouth')
    config_path = DATA / 'pacman.conf'
    low_memory = gs.value('starchLowMemory') is True
    with tempfile.TemporaryDirectory(prefix='sync-', dir=STATE) as directory:
        db = Path(directory)
        (db / 'local').mkdir()
        args = ['pacman', '--config', config_path, '--dbpath', db,
                '--logfile', STATE / 'pacman-preflight.log']
        command([*args, '-Sy', '--noconfirm'], timeout=300)
        packages = list(dict.fromkeys(packages + select_packages(args, STATE, KERNEL)))
        resolve_and_retain(args, db, packages, low_memory=low_memory)
    # Recheck after network operations, immediately before partition jobs run.
    check_disk_tree(json.loads(output(['lsblk', '--json', '--tree', '--bytes', '--paths', '--output',
                                     'PATH,TYPE,SIZE,RO,MOUNTPOINTS', '--', disk])), disk)
    selected_disk(gs)
    # Record only the resolved selection; no credentials or full global storage.
    (STATE / 'selection.json').write_text(json.dumps({
        'disk': disk, 'packages': packages, 'profile': PROFILE,
        'low_memory': low_memory,
        'repositories_sha256': hashlib.sha256(config_path.read_bytes()).hexdigest(),
    }))
