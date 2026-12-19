# COSMIC desktop

The live ISO signs you in automatically. Installed systems use COSMIC Greeter.
Both include Files, Terminal, Text Editor, desktop portals and GNOME Keyring.
Starch sets up the panel, dock, shortcuts, tiling, theme, wallpaper and
Viewer/VLC file associations at account creation. Later logins keep your changes.

## On-screen keyboard

Open the keyboard manually on either desktop. Automatic activation also
opens it for mouse clicks, so Starch sets `ime_activation` to `false` under
`/etc/skel/.local/state/cosmic/com.system76.CosmicOSK/v1/` before account
creation. The installer checks the new user's copy.

To switch an older account to manual activation, run these commands as
that user without sudo.

```sh
mkdir -p "${XDG_STATE_HOME:-$HOME/.local/state}/cosmic/com.system76.CosmicOSK/v1"
printf 'false\n' > "${XDG_STATE_HOME:-$HOME/.local/state}/cosmic/com.system76.CosmicOSK/v1/ime_activation"
```

Log out and back in if needed. Check that clicking or tapping a text field
leaves the keyboard closed and the manual control still opens it.
See the [COSMIC keyboard state schema](https://github.com/pop-os/cosmic-osk/blob/epoch-1.11.0/config/src/lib.rs).

## Automatic screen rotation

Rotation works in laptop mode too. The Starch helper uses `iio-sensor-proxy`
and `cosmic-randr` while your session is active and unlocked. It requires
a single active internal panel (eDP, LVDS or DSI). Docking, mirroring or
an unclear display layout pauses rotation. Resolution and refresh rate stay
the same. COSMIC handles touch mapping.

Use **Toggle Rotation Lock** in the application menu, or:

```sh
python3 /usr/lib/starch/rotation.py lock
python3 /usr/lib/starch/rotation.py unlock
python3 /usr/lib/starch/rotation.py status
```

Settings persist in `~/.config/starch/rotation.json`. Optional connector and
mounting overrides: `{"locked": false, "output": "eDP-2", "offset": 0}`.
Offsets may be 0, 90, 180 or 270 degrees. Prefer upstream hwdb fixes for sensor
calibration.

### Testing rotation

Unit tests cover overlay parity, padded display
reports, mode preservation and dock/mirror exclusion. The private D-Bus test
is `python3 tests/integration/rotation-dbus.py` (requires PyGObject and permission
to bind a temporary Unix socket). Hardware acceptance remains necessary:

1. Verify all four orientations with `monitor-sensor --accel` and `cosmic-randr list`.
2. Test touch at all screen corners, rotation lock, logout/login and suspend/resume.
3. Test inactive sessions, screen locking, daemon restart and dock/undock.
4. Confirm sensorless machines and external displays remain unaffected.

Maintained source: `packages/starch-rotation/root`. The installer stages it as
`rotation-overlay` and copies it to the live and installed roots before user creation.

Source interface: [COSMIC RandR 1.11 CLI](https://github.com/pop-os/cosmic-randr/blob/epoch-1.11.0/cli/src/main.rs).

## Fingerprint login

Open **Enroll** on the installed desktop to register a fingerprint.
After one failed attempt or a 10-second timeout, you can use your password.
Fingerprint login leaves GNOME Keyring locked because it needs your password.

## Ownership and startup

Arch supplies the greeter and daemon units, session launcher, D-Bus policy
and account definitions. Starch enables the vendor display manager without
unit overrides. The greeter uses `Wants=` for its daemon and restarts after
one second. The installer checks greeter account and directory ownership
after running scoped sysusers and tmpfiles commands.

Starch configures graphical boot, PipeWire sockets, WirePlumber and power
defaults. Review changes to `/etc/greetd/cosmic-greeter.toml` in any
`.pacnew` file before merging. It selects tty1 and authenticated login.

Keep `/usr/lib/starch-cosmic/greeter` until a boot test confirms the upstream
launcher provides equivalent XDG settings, private D-Bus lifetime and
diagnostics. The upstream launcher clears greeter state and suppresses output.

## Authentication baseline

Both images include Arch's `fprintd` and `libfprint` even without a reader.
Arch manages activation, permissions and updates. Older installations have
no desktop metapackage to add these dependencies automatically.

Greetd uses `/etc/pam.d/starch-greetd` for user login and keyring startup.
The TTY and locker use `/etc/pam.d/login`. Only greetd passes the password
to GNOME Keyring.

Both services expand Arch's local auth rules and retain the account, password
and session includes. The installed TTY/locker service also keeps util-linux's
leading nologin check. After faillock preauth, one fingerprint attempt has a
10-second timeout. An unavailable reader or unsuccessful attempt falls through
to systemd-homed and Unix password authentication. Success jumps of 3, 2 and
1 respectively land on pam_permit, preserving pam_env and faillock authsucc.
Password failure reaches faillock authfail. Global system-auth stays unchanged.

Pacman tracks login as a util-linux backup file. Review login.pacnew and
compare the expanded auth rules with system-local-login, system-login and
system-auth when pambase changes. Recheck the jumps before merging updates.

For release testing on a supported reader, check device discovery
with the fprintd Manager's `GetDevices` D-Bus method, then test
`fprintd-enroll` and `fprintd-verify` as a disposable test user. Test password
login and unlock on both that system and a machine without a reader.

The locker runs authentication and account checks without opening a session.
Greetd 0.10.3 uses `greetd-greeter` for the greeter account and falls back
to the general service if that PAM file is missing.

`profiles.py` accepts upstream 1.12.x patch releases for the checked COSMIC
components. ISO release checks require greeter and OSD from Arch `extra/1:1.12.0-1` because a packaging
revision can change locker PAM selection or native agent activation.
The [Arch 1.12 greeter recipe](https://gitlab.archlinux.org/archlinux/packaging/packages/cosmic-greeter/-/blob/1-1.12.0-1/PKGBUILD)
keeps [the PAM change](https://github.com/pop-os/cosmic-greeter/commit/ef1253aa2393666bb2a0b0132b722f51ec7ebbf3)
reverted, so the locker uses `login`. [COSMIC OSD](https://github.com/pop-os/cosmic-osd/blob/epoch-1.12.0/src/components/app.rs)
provides the native polkit agent. Online installations accept Arch packaging
revisions of the reviewed greeter and OSD versions.

## Verification and existing systems

Unit tests cover vendor-unit preservation, offline display-manager enablement,
PAM/keyring rules, overlay cleanup, native-agent selection, and live/installed overlay parity. They do not prove successful login or authentication.

Before release, test a fresh VM and an existing-installation clone: cold boot,
login/logout, incorrect passwords and account restrictions, lock/unlock,
keyring automatic unlocking, polkit authorization/cancellation, audio/portals,
restart/reboot, daemon failure recovery, and upstream package upgrades. Test
sensor rotation, touch mapping and suspend/resume on hardware. Preserve a
working non-root TTY login with sudo throughout authentication testing.
