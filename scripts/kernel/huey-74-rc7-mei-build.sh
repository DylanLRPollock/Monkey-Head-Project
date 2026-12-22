#!/usr/bin/env bash
# Build a separate MEI-patched 7.4-rc7 candidate; never install or boot it.
set -euo pipefail

usage() {
    echo "Usage: bash $0 VERIFIED_RC7_CHECKOUT RC6_BASELINE_CONFIG BUILD_PARENT [JOBS]"
}
if [[ ${1:-} == --help ]]; then usage; exit 0; fi
if (( $# < 3 || $# > 4 )); then usage >&2; exit 2; fi
(( EUID != 0 )) || { echo 'Build as an unprivileged user.' >&2; exit 1; }
src=$(realpath -e -- "$1")
baseline=$(realpath -e -- "$2")
parent=$(realpath -e -- "$3")
jobs=${4:-4}
[[ $jobs =~ ^[1-8]$ ]] || { echo 'Jobs must be between 1 and 8.' >&2; exit 2; }
[[ -f $baseline && -r $baseline && -d $parent && -w $parent ]]
upstream=0c2bc7e77f8a46125d6da37a048612fe7dd4be24
[[ $(git -C "$src" rev-parse HEAD) == "$upstream" ]] ||
    { echo 'Expected the pinned Linux 7.4-rc7 commit.' >&2; exit 1; }

release=7.4.0-rc7-huey-mei-test
pkgversion=7.4.0~rc7-1+hueymei1
work=$(mktemp -d "$parent/huey-rc7.XXXXXX")
printf 'Build workspace: %s\n' "$work"
exec > >(tee "$work/build.log") 2>&1
git clone --quiet --shared --no-checkout -- "$src" "$work/linux"
cd "$work/linux"
git -c advice.detachedHead=false checkout --quiet --detach "$upstream"

python3 - <<'PY'
import re
from pathlib import Path

header = Path("drivers/misc/mei/hw-me-regs.h")
table = Path("drivers/misc/mei/pci-me.c")
h, h_count = re.subn(
    r"^#define[ \t]+PCI_DEVICE_ID_INTEL_MEI_ADP_LP[ \t]+0x7[Aa]60[^\n]*\n",
    "", header.read_text(encoding="utf-8"), flags=re.M,
)
t, t_count = re.subn(
    r"^[ \t]*\{ PCI_DEVICE_DATA\(INTEL, MEI_ADP_LP, MEI_ME_PCH15_CFG\) \},[ \t]*\n",
    "", table.read_text(encoding="utf-8"), flags=re.M,
)
if (h_count, t_count) != (1, 1):
    raise SystemExit("Unexpected MEI definitions; no source files changed.")
if not re.search(r"\bPCI_DEVICE_ID_INTEL_MEI_RPL_S\s+0x7[Aa]68\b", h) or (
    "INTEL, MEI_RPL_S," not in t
):
    raise SystemExit("Expected real MEI target missing; no source files changed.")
header.write_text(h, encoding="utf-8")
table.write_text(t, encoding="utf-8")
PY
git diff --check
git --no-pager diff --stat
cp -- "$baseline" .config
scripts/config --set-str LOCALVERSION -huey-mei-test
scripts/config --disable LOCALVERSION_AUTO
mkdir "$work/tmp"
export TMPDIR="$work/tmp"
args=(LOCALVERSION= CC=/usr/bin/gcc RUSTC=/usr/bin/rustc BINDGEN=/usr/bin/bindgen)
make -s "${args[@]}" olddefconfig
actual=$(make -s "${args[@]}" kernelrelease)
[[ $actual == "$release" ]] ||
    { printf 'Unexpected kernelrelease: %s\n' "$actual" >&2; exit 1; }
for option in VMD BLK_DEV_NVME BLK_DEV_MD MD_RAID10 BTRFS_FS; do
    grep -E "^CONFIG_${option}=[my]$" .config ||
        { printf 'Required option missing: %s\n' "$option" >&2; exit 1; }
done
nice -n 5 make -j"$jobs" "${args[@]}" KDEB_PKGVERSION="$pkgversion" bindeb-pkg
for part in image headers; do
    package="linux-$part-$release"
    file="$work/${package}_${pkgversion}_amd64.deb"
    [[ $(dpkg-deb -f "$file" Package) == "$package" ]]
    printf 'Verified package name: %s\n' "$file"
done
printf 'BUILD COMPLETE (not installed or boot-qualified)\n'
