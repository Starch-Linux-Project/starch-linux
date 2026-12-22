# Build an ISO

Use an Arch Linux machine with internet access and at least 20 GiB free.
You'll need Archiso, Arch install scripts, Python and `cosmic-settings`.
For a regular user build, your account needs subordinate UID and GID mappings.

Add the [Update Utility files](linux-update-utility.md) first. From the
repository root, run both checks and fix any errors before building.

```sh
./build.sh --check
./scripts/build/calamares.sh --check
./build.sh --build
```

Look in `starch-out/run-*/` for the ISO and `SHA256SUMS`. The matching log
is in `build/logs/`. [Test the ISO](testing.md) before sharing it.

To free space, preview with `./clean.sh --dry-run work`. Running
`./clean.sh work` removes all build work directories and keeps the ISOs in
`starch-out/`.

Your going to need an luu-input folder with a Linux Update Utility appimage and an icon for it. Said icon is used for the .desktop file. 