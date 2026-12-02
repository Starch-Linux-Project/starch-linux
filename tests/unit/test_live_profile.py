import configparser
import json
import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
PROFILE = ROOT / "archiso/profile"
FS = PROFILE / "airootfs"

class LiveProfile(unittest.TestCase):
    def test_starch_identity_is_consistent(self):
        profiledef = (PROFILE / "profiledef.sh").read_text()
        self.assertIn('iso_name="starch-linux"', profiledef)
        self.assertIn('iso_label="STARCH_', profiledef)
        os_release = (FS / "etc/os-release").read_text()
        self.assertIn('NAME="Starch Linux"', os_release)
        self.assertIn('PRETTY_NAME="Starch Linux 1.4 Live"', os_release)
        self.assertIn('ID=starch', os_release)
        self.assertEqual((FS / "etc/hostname").read_text().strip(), "starch-live")
        self.assertTrue((FS / "etc/issue").read_text().startswith("Starch Linux Live"))
        self.assertEqual((FS / "etc/issue.net").read_text().strip(), "Starch Linux Live")
        visible_boot_files = [
            PROFILE / "grub/grub.cfg",
            PROFILE / "grub/loopback.cfg",
            PROFILE / "efiboot/loader/entries/01-archiso-linux.conf",
            PROFILE / "syslinux/archiso_head.cfg",
            PROFILE / "syslinux/archiso_sys-linux.cfg",
            PROFILE / "syslinux/archiso_pxe-linux.cfg",
        ]
        for path in visible_boot_files:
            text = path.read_text()
            self.assertIn("Starch Linux", text, path)
            self.assertNotIn("Arch Linux", text, path)

    def test_speech_options_describe_the_console(self):
        label = 'Boot with text-console speech'
        efi = (PROFILE / 'efiboot/loader/entries/02-archiso-speech-linux.conf').read_text()
        bios = (PROFILE / 'syslinux/archiso_sys-linux.cfg').read_text()
        self.assertIn('title    ' + label, efi.splitlines())
        self.assertIn('MENU LABEL ' + label, bios.splitlines())

    def test_desktop_boot_and_account_hook(self):
        units = FS / "etc/systemd/system"
        self.assertEqual((units / "default.target").readlink().name, "graphical.target")
        hook = configparser.ConfigParser(strict=False)
        hook.read(FS / "etc/pacman.d/hooks/90-starch-live-user.hook")
        self.assertEqual(hook["Trigger"]["Target"], "cosmic-session")
        script = hook["Action"]["Exec"].split()[-1]
        setup_script = FS / script.lstrip("/")
        self.assertTrue(setup_script.is_file())
        self.assertIn("'liveuser:password' | chpasswd", setup_script.read_text())
        self.assertIn("systemctl enable --force cosmic-greeter.service", setup_script.read_text())
        self.assertFalse((units / "getty@tty1.service.d/autologin.conf").exists())
        self.assertIn("root:/root:/usr/bin/bash", (FS / "etc/passwd").read_text())

    def test_network_manager_has_no_competing_enabled_backend(self):
        units = FS / "etc/systemd/system"
        self.assertEqual((units / "multi-user.target.wants/NetworkManager.service").readlink().name, "NetworkManager.service")
        for unit in ("systemd-networkd.service", "systemd-networkd.socket", "iwd.service"):
            self.assertEqual(str((units / unit).readlink()), "/dev/null")
        self.assertTrue((units / "multi-user.target.wants/systemd-resolved.service").is_symlink())
        self.assertTrue((FS / "etc/resolv.conf").is_symlink())

    def test_artwork_and_manifest_contract(self):
        config = json.loads((FS / "etc/fastfetch/config.jsonc").read_text())
        artwork = FS / config["logo"]["source"].lstrip("/")
        self.assertEqual(artwork.read_bytes(), (ROOT / "fastfetch-text").read_bytes())
        self.assertEqual(config["logo"]["position"], "top")
        packages = [line.strip() for line in (PROFILE / "packages.x86_64").read_text().splitlines() if line.strip() and not line.lstrip().startswith("#")]
        self.assertEqual(len(packages), len(set(packages)))
        self.assertTrue({"fish", "fuse2", "fastfetch", "nano", "btop", "cosmic-session", "cosmic-greeter", "cosmic-comp", "cosmic-osk", "networkmanager", "cosmic-terminal", "kdialog", "firefox", "cosmic-files", "base-devel", "qt6-base", "cmake", "jxrlib", "libavif", "libheif", "nftables"}.issubset(packages))
        self.assertNotIn("konsole", packages)
        self.assertIn("xorg-xwayland", packages)
        self.assertNotIn("plasma-x11-session", packages)
    def test_nftables_workstation_firewall(self):
        rules = (FS / "etc/nftables.conf").read_text()
        self.assertIn('table inet starch_filter', rules)
        self.assertIn('ct state { established, related } accept', rules)
        self.assertIn('chain input {', rules)
        self.assertIn('hook input priority filter; policy drop;', rules)
        self.assertNotIn('hook forward', rules)
        self.assertNotIn('flush ruleset', rules)
        self.assertIn('hook output priority filter; policy accept;', rules)
        unit = (FS / "etc/systemd/system/nftables.service.d/10-starch.conf").read_text().splitlines()
        self.assertIn("RemainAfterExit=yes", unit)
        self.assertEqual([line for line in unit if line.startswith("ExecReload=")],
                         ["ExecReload=", "ExecReload=/usr/bin/nft -f /etc/nftables.conf"])
        self.assertEqual([line for line in unit if line.startswith("ExecStop=")],
                         ["ExecStop=", "ExecStop=/usr/bin/nft destroy table inet starch_filter"])
        service = FS / "etc/systemd/system/multi-user.target.wants/nftables.service"
        self.assertEqual(str(service.readlink()), "/usr/lib/systemd/system/nftables.service")

    def test_installer_uses_wayland_socket_across_sudo(self):
        launcher = (FS / "usr/local/bin/starch-install").read_text()
        self.assertIn("--preserve-env=WAYLAND_DISPLAY", launcher)
        self.assertIn("export QT_QPA_PLATFORM=wayland", launcher)
        self.assertIn("export XDG_RUNTIME_DIR=/run/starch-installer/qt-runtime", launcher)
        self.assertIn('WAYLAND_DISPLAY="${XDG_RUNTIME_DIR:?}/$WAYLAND_DISPLAY"', launcher)
        self.assertIn("kdialog --title", launcher)
        self.assertIn('standard "Standard keyboard" on', launcher)
        self.assertIn("--standard-keyboard", launcher)
        self.assertIn("unset QT_IM_MODULE", launcher)
        self.assertIn("--standard-keyboard) export STARCH_INSTALLER_FULLSCREEN=1", launcher)
        self.assertIn("--on-screen-keyboard) unset STARCH_INSTALLER_FULLSCREEN", launcher)
        self.assertIn("--on-screen-keyboard", launcher)
        self.assertLess(launcher.index("cosmic-osk show"), launcher.index("sudo --preserve-env"))
        self.assertIn("cosmic-osk hide", launcher)
        self.assertNotIn("QT_IM_MODULE=qtvirtualkeyboard", launcher)
        self.assertIn("windowExpanding: normal", (ROOT / "calamares/branding/starch/branding.desc").read_text())
        self.assertNotIn("--preserve-env=WAYLAND_DISPLAY,XDG_RUNTIME_DIR", launcher)

    def test_linux_update_utility_archiso_permissions(self):
        profiledef = (PROFILE / "profiledef.sh").read_text()
        expected = {
            "/usr/local/bin/linux-update-utility.AppImage": "0:0:755",
            "/usr/share/starch-installer/target-overlay/usr/local/bin/linux-update-utility.AppImage": "0:0:755",
            "/usr/share/icons/hicolor/scalable/apps/linux-update-utility.svg": "0:0:644",
            "/usr/share/applications/linux-update-utility.desktop": "0:0:644",
        }
        for path, ownership_and_mode in expected.items():
            self.assertIn(f'["{path}"]="{ownership_and_mode}"', profiledef)
