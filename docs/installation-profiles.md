# Installing Starch Linux

**Back up the selected disk. Calamares erases the entire disk.** Keep an
internet connection throughout installation.

## Supported systems

Use an x86_64 PC with UEFI or legacy BIOS. Intel, AMD and NVIDIA graphics
support depends on the hardware. Older NVIDIA cards use Nouveau where possible.

Starch doesn't support manual partitioning, dual boot, offline installation,
full-disk encryption, Secure Boot, hibernation or snapshot rollback.
There are no ARM or 32-bit images. We're not enterprise, there aren't 100s
of devs. There are literally 2 of us, just making a simple Arch for personal
computing. 

## Before installation

The live ISO opens [COSMIC](cosmic.md) automatically. The installer defaults
to a standard keyboard. For touch input, choose **on-screen keyboard** at
launch and resize the window to keep the controls visible. The launcher
closes the keyboard on exit if it opened it.

Calamares resolves Arch package versions before partitioning and verifies
checksums and signatures before installation. Available RAM determines when
it downloads packages.

| RAM | Download timing |
| --- | --- |
| More than 2 GiB | Downloads to live `/tmp` first. A failed download or insufficient cache space stops installation before erasure. |
| 2 GiB or less | **Erases the disk first**, then downloads to the new root filesystem. Network or mirror failures can leave the disk unbootable. |

Low-memory mode is automatic. Its warning appears only in the Welcome page's
issues box. After partitioning, the installer must also refresh the Flathub
and COSMIC catalogs and install Enroll and its dependencies system-wide.
Failure at this step stops installation.

## Additional Software

Enter pacman package names and Flathub app IDs in their respective fields.
Separate entries with spaces, commas or newlines. Both fields are optional.
Calamares remembers entries when you go back, shows them in Summary and
installs each unique entry once per field. AUR packages aren't supported.

After validating the OS, Calamares installs the extras from the target's Arch
repositories or system-wide Flathub before unmounting. Nothing waits for
first login. The progress window shows elapsed time, live output and verified
results for each request.

- **Skip remaining optional installs** lets the current transaction finish.
  Downloads have a time limit. Writes and hooks can take longer.
- Invalid or unavailable packages produce warnings and installation continues.
  An interrupted pacman transaction stops remaining requests for inspection.
  Optional failures leave the installed OS in place.
- Select **Continue** to close the results, even if everything succeeded.
  Logs are in `/var/log/starch-installer/` on the installed system.

## What gets installed

Starch uses COSMIC Wayland with COSMIC Greeter, Arch's `linux` kernel,
systemd, Fish, ext4, zram and Limine. The installer adds CPU microcode and
graphics packages to the [base manifest](../manifests/minimal-packages.txt).
Virtio GPU guests get `vulkan-virtio`. Acceleration requires
[Mesa Venus](https://docs.mesa3d.org/drivers/venus.html) on the host.
Installation logs use the identifier `standard-cosmic`.

At boot, the Starch logo appears on black. UEFI uses a unified kernel image
splash. BIOS uses Plymouth (press **Escape** for boot text). Without a working
framebuffer you may see text only. The live BIOS menu has its own background.

## Updates and existing installations

Open **Linux Update Utility** from the application menu or COSMIC dock on
either desktop. Arch updates arrive directly, without Starch staging or
automatic rollback. An upstream update can break an installation.

A new ISO doesn't change your existing kernel, desktop or settings.
Starch has no dedicated update channel for bundled tools or defaults,
including the separately built Update Utility AppImage. See
[licensing](licensing.md) for redistribution and
[Limine maintenance](limine-maintenance.md) for bootloader updates.
