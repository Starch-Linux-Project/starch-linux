# Change the boot logo

Start with the [64 × 64 installer logo](../calamares/branding/starch/starchlinux.png).
The build copies it into the Plymouth theme for installed BIOS systems.

For installed UEFI systems, regenerate the bitmap with ImageMagick.
Run these commands from the repository root.

```sh
logo=calamares/branding/starch/starchlinux.png
bitmap=archiso/profile/airootfs/usr/share/starch/splash-starch.bmp
magick "$logo" -background black -alpha remove -alpha off -type TrueColor "BMP3:$bitmap"
```

The live BIOS menu uses a separate background. In the same shell, use
FFmpeg to place the logo above the menu.

```sh
ffmpeg -y -i "$bitmap" -vf 'pad=640:480:288:48:black,format=rgb24' \
  -frames:v 1 -update 1 archiso/profile/syslinux/splash.png
```

[Rebuild the ISO](building.md) and check each boot screen.
