# Installing Starch Linux

The installer configures COSMIC Wayland with COSMIC Greeter, the Arch `linux` kernel, systemd,
and official Arch repositories. The live ISO uses the regular Arch kernel and
starts COSMIC automatically. Both use the Starch COSMIC defaults for the panel,
dock, theme, wallpaper, desktop shortcuts, and on-screen keyboard.

At 2 GiB of RAM or less, the installer automatically enables **low-memory mode**
and shows a warning only in the Welcome page’s issues box. There is no manual override.
Both modes resolve Arch package versions before partitioning and verify
checksums and signatures before installation.

- With low-memory mode enabled, Calamares **erases the disk before downloading
  the packages**. It uses temporary space on the new root filesystem. A network
  failure or a package disappearing from the mirrors can leave the disk unbootable.
- With it disabled, Calamares downloads the packages to live `/tmp` first.
  Insufficient cache space or a failed Arch download stops installation before erasure.

The installed system uses ext4, zram, and Limine with UEFI or legacy BIOS. An internet connection is
required. After partitioning, target configuration downloads the Flathub and
COSMIC catalogs and installs Enroll and its Flatpak dependencies system-wide.
Keep the network connected through this step. A failure stops installation.
See [supported installation options](decisions.md).

## Additional Software

Optionally enter **Pacman package names** and
**Flathub app IDs** in separate fields. Separate entries with spaces, commas,
or newlines. Both fields start empty; there are no presets or AUR support.
Entries survive backward navigation and appear in Summary. Duplicate entries
are installed once per field.

Optional installs run in the mounted target only after essential OS installation
and validation succeed, immediately before unmounting. Pacman uses the target's
configured Arch repositories. Flathub
apps install system-wide; the Flathub remote is added if missing. No installation
is deferred to first boot or login.

A separate progress window shows each requested install, its elapsed time, and
live package-manager output. Each request is checked in the installed package
database before being reported as installed. **Skip remaining
optional installs** waits for the current transaction to finish, then skips the
rest without interrupting package writes. Failed or invalid requests appear as
warnings. An interrupted pacman transaction is reported separately and skips remaining requests for inspection. Downloads use a time limit. Package writes and hooks may finish at their own pace. For ordinary unavailable packages, other requests continue, and the completed OS installation is neither
failed nor rolled back. Results remain visible until you choose **Continue**,
including when all requests succeeded. Failure output stays in the results when the next request
starts. Per-request outcomes and package command logs are retained under
`/var/log/starch-installer/` in the target.

## Updates and existing installations

Starch uses Arch's rolling repositories for desktop and system packages.
The new kernel default applies to fresh installations. Existing installations
keep their current kernel and desktop.

The target package requests are recorded in
[the installation manifest](../manifests/minimal-packages.txt). Preflight adds
hardware-specific microcode and graphics packages and adds Plymouth for BIOS.
Guests with a device bound to the Linux virtio GPU driver also request Arch's
`vulkan-virtio`. Vulkan acceleration requires a host configured for
[Mesa Venus](https://docs.mesa3d.org/drivers/venus.html).
The historical `standard-cosmic` identifier remains in installation logs.
