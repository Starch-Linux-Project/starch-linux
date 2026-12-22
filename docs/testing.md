# Test a build

Run the unit tests from the repository root.

```sh
python3 -m unittest discover -s tests/unit -v
```

## Try the ISO in a virtual machine

1. In the build's output directory, run `sha256sum -c SHA256SUMS`.
2. Boot the ISO with 4 GiB of RAM and a blank virtual disk.
   **The installer erases the selected disk.** Keep host disks disconnected.
3. Check that COSMIC opens automatically. Connect to the internet and install.
4. Eject the ISO, restart and sign in. Try networking, sound and the apps
   you selected during installation.

Repeat with a fresh disk for each firmware mode, UEFI and legacy BIOS.
Report the ISO filename, firmware mode, first failed step and any workaround.
