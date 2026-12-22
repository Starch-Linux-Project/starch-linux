# How the installer works

The live desktop and the installed system have separate package lists.
Changing one doesn't automatically change the other.

1. Archiso builds the live desktop from [the live profile](../archiso/profile/).
2. Calamares checks the requested packages before it erases the selected disk.
3. `pacstrap` installs a fresh system from the [base package list](../manifests/minimal-packages.txt)
   plus hardware-specific packages.
4. The installer sets up COSMIC and Limine, checks the system, then installs
   any optional software you requested.

See [the job order](../calamares/settings.conf) and [installer scripts](../scripts/installer/).
The [installation guide](installation-profiles.md) explains when downloads happen.
