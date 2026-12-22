# Bundle Linux Update Utility

The utility is built separately. Before you [build an ISO](building.md),
create `luu-input/` at the repository root and put two files in it.

- One Linux Update Utility executable ending in `.AppImage`
- One icon ending in `.svg`

Use regular files. The build rejects symbolic links and duplicate matches.
Git ignores this directory.

The build includes both files on the live desktop and in new installations.
The [launcher](../packages/linux-update-utility/linux-update-utility.desktop)
opens `/usr/local/bin/linux-update-utility.AppImage`.

Rebuilding the ISO won't update existing installations. Check the
[redistribution terms](licensing.md) before sharing an image.
