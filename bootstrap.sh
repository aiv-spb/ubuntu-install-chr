#!/usr/bin/env bash
# Prepare a disposable Ubuntu BIOS VM for CHR testing. Never writes a disk.
set -Eeuo pipefail
if (( EUID == 0 )); then
  echo 'Run as the SSH user, not root; sudo is used only for apt.' >&2
  exit 1
fi
for tool in sudo apt-get; do
  command -v "$tool" >/dev/null || { echo "Missing $tool" >&2; exit 1; }
done
[[ -n ${SSH_CONNECTION:-${SSH_CLIENT:-}} ]] || { echo 'Run from an SSH session.' >&2; exit 1; }
sudo apt-get update
sudo apt-get install -y git python3 iproute2 util-linux busybox-static file
target="$HOME/ubuntu-install-chr"
[[ ! -e $target ]] || { echo "Already exists: $target; refusing to overwrite" >&2; exit 1; }
git clone --depth 1 --branch v0.1.1-test https://github.com/aiv-spb/ubuntu-install-chr.git "$target"
echo "Prepared: $target"
echo 'No disk was written. Review README.md and identify the system disk with lsblk.'
echo "Next: cd '$target' && lsblk -o NAME,SIZE,TYPE,MOUNTPOINTS"
echo 'Then run sudo -E ./install-chr.sh --version 7.16.1 --disk /dev/REPLACE_WITH_SYSTEM_DISK'
