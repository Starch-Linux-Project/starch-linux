#!/usr/bin/env bash
set -euo pipefail
build_started_seconds=$SECONDS
REPO_ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
source "$REPO_ROOT/scripts/build/paths.sh"
if (( $# != 1 )) || [[ $1 != --check && $1 != --build && $1 != --compile ]]; then
    echo 'Usage: build.sh --check | --build | --compile' >&2
    exit 2
fi
failed=0
for tool in mkarchiso pacman pacman-key realpath df mountpoint python3 cosmic-settings sha256sum tee; do
    if ! command -v "$tool" >/dev/null; then echo "Missing tool: $tool" >&2; failed=1; fi
done
for name in work cache logs; do
    if ! validate_generated_dir "$name"; then failed=1; fi
done
if [[ -L "$REPO_ROOT/starch-out" || ( -e "$REPO_ROOT/starch-out" && ! -d "$REPO_ROOT/starch-out" ) ]]; then
    echo 'Refusing symlink or non-directory ISO output root' >&2
    failed=1
fi
if mountpoint -q "$REPO_ROOT/starch-out"; then
    echo 'Refusing mounted ISO output root' >&2
    failed=1
fi
for file in profiledef.sh packages.x86_64 pacman.conf; do
    if [[ ! -f "$REPO_ROOT/archiso/profile/$file" ]]; then echo "Missing profile file: $file" >&2; failed=1; fi
done
if [[ ! -d "$REPO_ROOT/archiso/profile/airootfs" ]]; then echo 'Missing profile airootfs directory' >&2; failed=1; fi
if [[ -L "$REPO_ROOT/wallpapers" || ! -d "$REPO_ROOT/wallpapers" ]]; then
    echo 'wallpapers must be a real directory' >&2
    failed=1
fi
shopt -s nullglob
luu_appimages=("$REPO_ROOT/luu-input/"*.AppImage)
luu_icons=("$REPO_ROOT/luu-input/"*.svg)
if (( ${#luu_appimages[@]} != 1 )); then
    echo 'luu-input must contain exactly one *.AppImage file' >&2
    failed=1
elif [[ ! -f ${luu_appimages[0]} || -L ${luu_appimages[0]} ]]; then
    echo 'The Linux Update Utility AppImage must be a regular, non-symlink file' >&2
    failed=1
fi
if (( ${#luu_icons[@]} != 1 )); then
    echo 'luu-input must contain exactly one *.svg icon file' >&2
    failed=1
elif [[ ! -f ${luu_icons[0]} || -L ${luu_icons[0]} ]]; then
    echo 'The Linux Update Utility icon must be a regular, non-symlink file' >&2
    failed=1
fi
available=$(df -Pk -- "$REPO_ROOT" | awk 'NR==2 {print $4}')
if [[ ! $available =~ ^[0-9]+$ ]] || (( available < 20 * 1024 * 1024 )); then
    echo 'Need at least 20 GiB available' >&2; failed=1
fi
(( failed == 0 )) || exit "$failed"
[[ $1 != --check ]] || exit 0
mkdir -p -- "$REPO_ROOT/build/"{work,cache,logs} "$REPO_ROOT/starch-out"
for name in work cache logs; do
    generated_dir="$REPO_ROOT/build/$name"
    if [[ ! -w $generated_dir || ! -x $generated_dir ]]; then
        printf 'Generated directory is not writable by the current user: %s\n' "$generated_dir" >&2
        printf 'Remove the stale generated directory with: sudo ./clean.sh %s\n' "$name" >&2
        exit 1
    fi
done
if [[ ! -w "$REPO_ROOT/starch-out" || ! -x "$REPO_ROOT/starch-out" ]]; then
    printf 'ISO output directory is not writable by the current user: %s\n' "$REPO_ROOT/starch-out" >&2
    exit 1
fi
if (( EUID != 0 )); then
    # Archiso 90 supports rootless builds with subordinate UID/GID mappings.
    unshare --map-auto --map-root-user -- true
fi
# Build/reuse the pinned installer in an isolated official-Arch build root.
"$REPO_ROOT/scripts/build/calamares.sh" --ensure
# Fresh paths avoid mkarchiso's run-once markers reusing an older profile.
run_dir=$(mktemp -d "$REPO_ROOT/build/work/run-XXXXXXXX")
run_id=${run_dir##*/}
output="$REPO_ROOT/starch-out/$run_id"
if [[ $1 == --compile ]]; then
    output="$run_dir/artifacts"
fi
mkdir -- "$output"
log="$REPO_ROOT/build/logs/$run_id.log"
exec > >(tee "$log") 2>&1
printf 'Build output: %s\nBuild log: %s\n' "$output" "$log"
report_exit() {
    local build_status=$?
    if (( build_status != 0 )); then
        printf 'Build failed (exit %s). See %s\n' "$build_status" "$log"
    fi
}
trap report_exit EXIT
# Snapshot inputs so edits during a build cannot change what it consumes.
cp -a -- "$REPO_ROOT/archiso/profile" "$run_dir/profile"
cp -a -- "$REPO_ROOT/luu-input" "$run_dir/luu-input"
cp -a -- "$REPO_ROOT/wallpapers" "$run_dir/wallpapers"
cp -a -- "$REPO_ROOT/themes" "$run_dir/themes"
python3 "$REPO_ROOT/scripts/build/stage-installer.py" "$run_dir/profile" "$run_dir/luu-input" "$run_dir/wallpapers" "$run_dir/themes"
cp -a -- "$REPO_ROOT/build/calamares/cosmic-repo" "$run_dir/installer-repo"
printf '\ncalamares-starch\n' >>"$run_dir/profile/packages.x86_64"
printf '\n[starch]\nSigLevel = Optional TrustAll\nServer = file://%s\n' "$run_dir/installer-repo" >>"$run_dir/profile/pacman.conf"
# Rootless pacstrap cannot write to the host's root-owned GPGDir. Build a
# private trust database from the installed official Arch keyring instead.
keyring="$run_dir/pacman-gnupg"
keyring_command=(pacman-key --gpgdir "$keyring")
if (( EUID != 0 )); then
    keyring_command=(unshare --map-auto --map-root-user -- "${keyring_command[@]}")
fi
"${keyring_command[@]}" --init
"${keyring_command[@]}" --populate archlinux
python3 - "$run_dir/profile/pacman.conf" "$REPO_ROOT/build/cache" "$keyring" <<'CONFIG'
import pathlib, sys
p = pathlib.Path(sys.argv[1])
p.write_text(p.read_text().replace('[options]\n', '[options]\nCacheDir = ' + sys.argv[2] + '\nGPGDir = ' + sys.argv[3] + '\n', 1))
CONFIG
# Resolve against a fresh, empty local database so host packages cannot hide
# dependencies. Use the same snapshot repository and keyring as mkarchiso.
live_db="$run_dir/live-preflight-db"
mkdir -p "$live_db/local"
live_pacman=(pacman --config "$run_dir/profile/pacman.conf" --dbpath "$live_db"
    --logfile "$run_dir/live-preflight.log")
if (( EUID != 0 )); then
    live_pacman=(unshare --map-auto --map-root-user -- "${live_pacman[@]}")
fi
"${live_pacman[@]}" -Sy --noconfirm
mapfile -t live_requests < <(sed 's/#.*//; /^[[:space:]]*$/d' "$run_dir/profile/packages.x86_64")
"${live_pacman[@]}" -Sp --noconfirm --print-format '%r %n %v' -- "${live_requests[@]}" >"$run_dir/live-resolution.txt"
PYTHONPATH="$REPO_ROOT/scripts/installer" python3 -B -c \
    'from profiles import check_cosmic_closure; import sys; check_cosmic_closure(sys.stdin.read(), live=True)' <"$run_dir/live-resolution.txt"
# Let the live image derive reserved account names from the target package closure.
mapfile -t target_requests < "$REPO_ROOT/manifests/minimal-packages.txt"
"${live_pacman[@]}" -Sp --noconfirm --print-format '%n' -- "${target_requests[@]}" >"$run_dir/profile/airootfs/usr/share/starch-installer/target-package-names.txt"
if ! pacman -Q archiso >"$output/build-report.txt"; then
    printf 'archiso package version unavailable (host pacman query failed)\n' >"$output/build-report.txt"
    sha256sum -- "$(command -v mkarchiso)" >>"$output/build-report.txt"
fi
cat "$run_dir/installer-repo/package-version.txt" >>"$output/build-report.txt"
cp -- "$REPO_ROOT/manifests/minimal-packages.txt" "$output/target-requested-packages.txt"
cp -a -- "$run_dir/installer-repo/sources" "$output/calamares-sources"
cp -a -- "$run_dir/installer-repo/notices" "$output/calamares-notices"
tar -C "$REPO_ROOT" -czf "$output/starch-installer-source.tar.gz" build.sh scripts calamares manifests packages/calamares packages/starch-cosmic packages/starch-rotation packages/linux-update-utility wallpapers tests README.md docs/third-party-provenance.tsv docs/cosmic.md
cp -- "$run_dir/profile/packages.x86_64" "$output/requested-packages.txt"
# Preserve the exact source profile, including symlinks and file permissions.
tar -C "$run_dir" -czf "$output/profile-source.tar.gz" profile
sha256sum "$output/profile-source.tar.gz" >>"$output/build-report.txt"
mkarchiso -v -w "$run_dir/work" -o "$output" "$run_dir/profile"
cp -- "$run_dir/work/iso/arch/pkglist.x86_64.txt" "$output/live-packages.txt"
if (( EUID == 0 )); then
    python3 "$REPO_ROOT/scripts/validate/built-live.py" "$run_dir/work/x86_64/airootfs" "$output/live-packages.txt"
else
    unshare --map-auto --map-root-user -- python3 "$REPO_ROOT/scripts/validate/built-live.py" "$run_dir/work/x86_64/airootfs" "$output/live-packages.txt"
fi
awk '$1 == "linux" || $1 == "cosmic-session" || $1 == "cosmic-greeter" || $1 == "fastfetch"' "$output/live-packages.txt" >>"$output/build-report.txt"
isos=("$output/"*.iso)
(( ${#isos[@]} == 1 )) || { echo 'Expected exactly one ISO' >&2; exit 1; }
if [[ $1 == --compile ]]; then
    # Hash the final name in the private run before publishing the pair.
    final_name="${isos[0]##*/}"
    final_name="${final_name%.iso}-$run_id.iso"
    mv -- "${isos[0]}" "$output/$final_name"
    isos=("$output/$final_name")
fi
(cd -- "$output" && sha256sum -- "${isos[0]##*/}" >SHA256SUMS)
if [[ $1 == --compile ]]; then
    destination="$REPO_ROOT/starch-out/$final_name"
    ln -- "$output/SHA256SUMS" "$destination.sha256"
    if ! ln -- "${isos[0]}" "$destination"; then
        rm -- "$destination.sha256"
        exit 1
    fi
    rm -- "${isos[0]}"
    isos=("$destination")
fi
printf 'Build and filesystem validation passed; VM boot remains untested.\n' >>"$output/build-report.txt"
printf 'ISO ready: %s\n' "${isos[0]}"
build_elapsed_seconds=$((SECONDS - build_started_seconds))
printf 'Total build time: %dh %02dm %02ds\n' \
    "$((build_elapsed_seconds / 3600))" \
    "$((build_elapsed_seconds / 60 % 60))" \
    "$((build_elapsed_seconds % 60))"
