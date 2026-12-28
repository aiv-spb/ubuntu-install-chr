#!/usr/bin/env bash
# Interactive test installer: prepares Ubuntu, then writes only after confirmation.
set -Eeuo pipefail
for tool in apt-get; do
  command -v "$tool" >/dev/null || { echo "Missing $tool" >&2; exit 1; }
done
[[ -n ${SSH_CONNECTION:-${SSH_CLIENT:-}} ]] || { echo 'Run from an SSH session.' >&2; exit 1; }
as_root() {
  if (( EUID == 0 )); then "$@"; else sudo -E "$@"; fi
}
if (( EUID != 0 )); then
  command -v sudo >/dev/null || { echo 'Missing sudo' >&2; exit 1; }
fi
as_root apt-get update
as_root apt-get install -y git python3 iproute2 util-linux busybox-static file
target="$HOME/ubuntu-install-chr-v0.1.3-test"
[[ ! -e $target ]] || { echo "Already exists: $target; refusing to overwrite" >&2; exit 1; }
git clone --depth 1 --branch v0.1.3-test https://github.com/aiv-spb/ubuntu-install-chr.git "$target"
cd "$target"
echo 'This will install CHR only on a disposable BIOS VM. The selected disk will be ERASED.'
lsblk -o NAME,SIZE,TYPE,MOUNTPOINTS
printf 'Whole Ubuntu system disk (example /dev/vda): ' >/dev/tty
IFS= read -r disk </dev/tty
printf 'Official MikroTik CHR version (example 7.16.1): ' >/dev/tty
IFS= read -r version </dev/tty
[[ -n $disk && -n $version ]] || { echo 'Disk and version are required' >&2; exit 1; }
as_root ./install-chr.sh --version "$version" --disk "$disk" </dev/tty
printf 'Preflight passed. Continue to FULL DISK ERASE? Type YES: ' >/dev/tty
IFS= read -r answer </dev/tty
[[ $answer == YES ]] || { echo 'Stopped without disk write.'; exit 0; }
as_root ./install-chr.sh --version "$version" --disk "$disk" --write </dev/tty
