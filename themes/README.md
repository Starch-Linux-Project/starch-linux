# Starch COSMIC themes

If you exported a theme from COSMIC Settings, follow the steps below.
The ISO build turns your `.ron` files into presets that users can select
in **Appearance**. You can skip the native bundle section.

## Add a theme from COSMIC Settings

Here's how to add a theme called Forest.

1. Create a folder named `themes/forest/`.
2. Save your COSMIC Settings exports there as `forest-dark.ron`,
   `forest-light.ron`, or both. Use the same name as the folder before
   `-dark` or `-light`.
3. Put the matching wallpaper in `wallpapers/forest.jpg`. You don't need
   a second copy inside the theme folder.

With both variants, your files should look like this:

```text
themes/
└── forest/
    ├── forest-dark.ron
    └── forest-light.ron
wallpapers/
└── forest.jpg
```

The **palette name** inside each `.ron` file is what users see in Appearance.

The **folder name** tells the build which wallpaper to use. Each exported
theme needs exactly one matching image in the [wallpaper collection](../wallpapers/README.md).
The build ignores capitalization and file extensions, so `Forest.png` also
matches `forest/`. If both `Forest.png` and `forest.jpg` exist, the build fails.

## Choose defaults for new accounts

The theme and first-login wallpaper are separate choices. To use Forest
for both, put one line in each file.

| File | Contents | What it sets |
| --- | --- | --- |
| [themes/default.txt](default.txt) | `forest` | Theme folder for new accounts |
| [wallpapers/default.txt](../wallpapers/default.txt) | `forest.jpg` | Wallpaper shown at first login |

Starch starts in dark mode, so the default theme **must include a dark export**
(`forest-dark.ron` in this example). If you also supply the light variant,
Starch sets up both. Users can switch or customize their theme afterward.

## Install an existing native COSMIC bundle

Use this section if your theme came as a set of directories ending in
`.Theme` and `.Builder`.

1. Create a folder under `themes/` named after the wallpaper. For example,
   `themes/meridian/` pairs with `wallpapers/meridian.jpg`.
2. Place the matching `com.system76.CosmicThemeBundle.<slug>.Theme` and
   `com.system76.CosmicThemeBundle.<slug>.Builder` directories directly
   inside that folder. Keep the bundle's own identifier in place of `<slug>`.
3. Include the `.Package` directory and any `LICENSE` files if provided.

All bundles in the same folder share the matching wallpaper. The build
writes the installed image path to each bundle's `.Background/v1/base`.
If there's no matching image, include each bundle's own `.Background`
directory alongside its `.Theme` and `.Builder` directories.
