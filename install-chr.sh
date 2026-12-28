#!/usr/bin/env bash
# EXPERIMENTAL BIOS-only CHR installer for a disposable Ubuntu VM.
set -Eeuo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
usage() { echo "Usage: sudo -E ./install-chr.sh --version X.Y.Z --disk /dev/vda [--write]"; }
version=''; disk=''; write=false
while (($#)); do
  case "$1" in
    --version) version=${2:?}; shift 2;;
    --disk) disk=${2:?}; shift 2;;
    --write) write=true; shift;;
    -h|--help) usage; exit 0;;
    *) usage >&2; exit 2;;
  esac
done
[[ $version =~ ^[0-9]+\.[0-9]+\.[0-9]+$ && -n $disk ]] || { usage >&2; exit 2; }
(( EUID == 0 )) || { echo 'Run as root with sudo -E' >&2; exit 1; }
[[ ! -d /sys/firmware/efi ]] || { echo 'UEFI detected: official CHR UEFI image is not verified; refusing before disk write' >&2; exit 1; }
[[ -n ${SSH_CONNECTION:-${SSH_CLIENT:-}} ]] || { echo 'SSH client missing; use sudo -E from the current SSH session' >&2; exit 1; }
for tool in python3 ip lsblk findmnt readlink blockdev busybox file df cp sync swapoff mount umount; do
  command -v "$tool" >/dev/null || { echo "Missing $tool" >&2; exit 1; }
done
file -b "$(command -v busybox)" | grep -q 'statically linked' || { echo 'Install busybox-static' >&2; exit 1; }
disk=$(readlink -f -- "$disk")
[[ -b $disk && $(lsblk -dnro TYPE -- "$disk") == disk ]] || { echo 'Target must be a whole block disk' >&2; exit 1; }
root_source=$(readlink -f -- "$(findmnt -no SOURCE /)")
root_parent=$(lsblk -no PKNAME -- "$root_source" | head -n1)
[[ -n $root_parent && $disk == "/dev/$root_parent" ]] || { echo "Target $disk is not the direct Ubuntu boot disk; unsupported layout" >&2; exit 1; }
echo "BIOS · Ubuntu root: $root_source · selected disk: $disk ($(blockdev --getsize64 "$disk") bytes)"
python3 download.py --version "$version" --output ./chr-downloads
source_image="$(pwd)/chr-downloads/chr-${version}.img"
[[ -s $source_image ]] || { echo 'Verified CHR image missing' >&2; exit 1; }
image_bytes=$(stat -c %s "$source_image")
(( image_bytes < $(blockdev --getsize64 "$disk") )) || { echo 'CHR image is larger than target disk' >&2; exit 1; }
if ! $write; then
  echo 'PREFLIGHT ONLY. No disk write. For disposable test VM only, rerun with --write.'
  exit 0
fi
ramdir=$(mktemp -d /dev/shm/chr-install.XXXXXXXX)
trap 'rm -rf -- "$ramdir"' EXIT
available=$(df -B1 --output=avail /dev/shm | tail -n1)
(( available > image_bytes + 128*1024*1024 )) || { echo 'Not enough free RAM in /dev/shm' >&2; exit 1; }
cp -- "$(command -v busybox)" "$ramdir/busybox"
cp -- "$source_image" "$ramdir/chr.img"
python3 prepare-autorun.py --image "$ramdir/chr.img"
echo "WARNING: all data on $disk will be destroyed. Provider console/recovery access is required."
printf 'Type exactly "ERASE %s" to write: ' "$disk" >&2
IFS= read -r answer </dev/tty
[[ $answer == "ERASE $disk" ]] || { echo 'Cancelled'; exit 1; }
cat > "$ramdir/write.sh" <<'EOF'
#!/bin/sh
BB=$1; IMAGE=$2; DISK=$3
$BB sync
echo 1 >/proc/sys/kernel/sysrq
echo u >/proc/sysrq-trigger
$BB sleep 3
$BB dd if="$IMAGE" of="$DISK" bs=4M || exit 1
$BB sync
echo s >/proc/sysrq-trigger
$BB sleep 2
echo b >/proc/sysrq-trigger
EOF
swapoff -a
sync
echo 'Point of no return: remount read-only, overwrite disk, force reboot.' >&2
trap - EXIT
exec "$ramdir/busybox" sh "$ramdir/write.sh" "$ramdir/busybox" "$ramdir/chr.img" "$disk"
