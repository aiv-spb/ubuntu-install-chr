# Experimental MikroTik CHR installer for disposable Ubuntu BIOS VMs

`bootstrap.sh` provides one interactive flow: install dependencies, clone this pinned test release, show disks, run a no-write preflight, then ask `YES` before invoking `--write`. The installer itself separately requires the exact `ERASE /dev/...` phrase. Never run this on a production server.
It accepts a direct root SSH login or a normal SSH user with `sudo`; in both cases the SSH client address must be available in the environment.

**Warning:** `--write` irreversibly erases the entire selected system disk and reboots the VM. Use only on a disposable test VM with provider console/recovery access. This version has not yet passed an end-to-end VM test. Do not use on a production VPS.

It installs the official MikroTik CHR RAW image without a third partition. It does **not** use a third-party UEFI image: UEFI is detected automatically and refused before any disk write. A `/32` address with an explicit `onlink` default gateway has experimental support; other off-subnet gateways are refused. The `/32` path has unit tests but no CHR boot/network test yet.

## Clean Ubuntu test VM

From an IPv4 SSH session, with a direct non-LVM system disk:

```bash
sudo apt update
sudo apt install -y git python3 iproute2 util-linux busybox-static file

git clone https://github.com/aiv-spb/ubuntu-install-chr.git
cd install-chr
lsblk -o NAME,SIZE,TYPE,MOUNTPOINTS
sudo -E ./install-chr.sh --version 7.16.1 --disk /dev/vda
```

Replace `7.16.1` with a version **you have verified on MikroTik's official Long-term download page**, and `/dev/vda` with the whole Ubuntu system disk shown by `lsblk`. The command above only checks/downloads; it does not write. To actually erase the disposable VM, run the same command with `--write`:

```bash
sudo -E ./install-chr.sh --version 7.16.1 --disk /dev/vda --write
```

The script downloads the official CHR ZIP and its vendor SHA-256, verifies it, copies the image to RAM, asks twice for your admin password (5–64 characters from `A-Z a-z 0-9 . _ -`), asks for additional admin IPv4/CIDR entries, embeds `autorun.scr`, and asks you to type `ERASE /dev/vda`. The current SSH client's IPv4 is automatically put in `L777_admin`; if it cannot be detected, the installation stops. Do not put passwords in command arguments. No unattended bypass of the final erase confirmation exists.

The `autorun.scr` comes from this repository's first version, with IPv6 disabled and SSH/WinBox accepted from `L777_admin`. Other VPN servers from the upstream reference script are not installed. No third partition is created: prior testing showed CHR expanding partition 2 over a third partition. After writing, SSH drops and the VM force-reboots. Verify the CHR console, network, `L777_admin`, SSH/WinBox, and fanout/firewall rules before considering a production rollout.

## Limitations

- BIOS only; UEFI refuses. No claim of UEFI support with official images.
- Direct non-LVM root partition only. `/32` requires an `onlink` default gateway and remains unverified on a booted CHR.
- Exact Long-term release selection is manual; the example version is not a claim that it is currently Long-term.
- `autorun.scr` import and this writer have not yet been end-to-end tested on this release. Keep recovery access and do not assume success from `dd` alone.
- The password is temporarily embedded in the RAM image, not printed. The autorun deletes itself after execution, but confirm this on the test VM.

## Источники

- Образ CHR и опубликованная контрольная сумма SHA-256: `https://download.mikrotik.com/routeros/` (официальный сервер MikroTik).
- Исходный код этого установщика: `https://github.com/aiv-spb/ubuntu-install-chr`.
- Метод записи `/rw/autorun.scr` изучен по `skurudo/mikrotik-chr-installer` и нашей первой версии `aiv-spb/install-chr`; сторонний UEFI-образ и VPN-скрипты не используются.
