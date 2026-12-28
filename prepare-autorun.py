#!/usr/bin/env python3
"""Inject basic static IPv4 and admin password into CHR RAW image partition 2.

Experimental: follows the upstream installer's /rw/autorun.scr approach.
Must run before the live disk overwrite, as root on the source Ubuntu.
"""
import argparse
import getpass
import ipaddress
import json
import os
import pathlib
import re
import struct
import subprocess
import sys
import tempfile


def run(*args, **kwargs):
    return subprocess.run(args, check=True, **kwargs)


def network():
    routes = json.loads(run('ip', '-4', '-j', 'route', 'show', 'default', stdout=subprocess.PIPE, text=True).stdout)
    routes = [r for r in routes if r.get('gateway') and r.get('dev')]
    if len(routes) != 1:
        raise ValueError(f'expected exactly one IPv4 default route, found {len(routes)}')
    dev, gateway = routes[0]['dev'], ipaddress.IPv4Address(routes[0]['gateway'])
    records = json.loads(run('ip', '-4', '-j', 'addr', 'show', 'dev', dev, stdout=subprocess.PIPE, text=True).stdout)
    addresses = [ipaddress.IPv4Interface(f"{a['local']}/{a['prefixlen']}")
                 for r in records for a in r.get('addr_info', []) if a.get('family') == 'inet' and a.get('scope') == 'global']
    if len(addresses) != 1:
        raise ValueError(f'expected exactly one global IPv4 address on {dev}, found {len(addresses)}')
    return dev, addresses[0], gateway


def ssh_peer():
    # OpenSSH sets these in the login session. Never infer the address from a
    # hostname or public IP service; a jump host/NAT may be the real peer.
    for key in ('SSH_CONNECTION', 'SSH_CLIENT'):
        fields = os.environ.get(key, '').split()
        if fields:
            try:
                return ipaddress.IPv4Address(fields[0])
            except ipaddress.AddressValueError:
                pass
    return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--image', required=True, type=pathlib.Path)
    parser.add_argument('--network-only', action='store_true', help='show detected network without changing image')
    args = parser.parse_args()
    dev, address, gateway = network()
    print(f'Detected Linux NIC: {dev}; IPv4: {address}; gateway: {gateway}; CHR NIC: ether1')
    peer = ssh_peer()
    print(f'Detected SSH client for L777_admin: {peer}' if peer else
          'SSH client IP not detected; installation will stop')
    if args.network_only:
        return
    if os.geteuid() != 0:
        raise ValueError('run as root')
    password = getpass.getpass('Choose CHR admin password (5-64 letters/digits/._-): ')
    if not re.fullmatch(r'[A-Za-z0-9._-]{5,64}', password):
        raise ValueError('password must be 5-64 letters/digits/._-')
    if getpass.getpass('Repeat CHR admin password: ') != password:
        raise ValueError('passwords do not match')
    raw_admin = input('Additional L777_admin IPv4/CIDR (comma-separated, optional): ')
    admin_entries = ([str(peer)] if peer else []) + [
        entry.strip() for entry in raw_admin.split(',') if entry.strip()
    ]
    admin_entries = list(dict.fromkeys(admin_entries))
    if not admin_entries:
        raise ValueError('at least one admin address is required')
    for entry in admin_entries:
        try:
            ipaddress.IPv4Network(entry, strict=False)
        except ValueError as exc:
            raise ValueError(f'invalid admin IPv4/CIDR: {entry}') from exc
    if not peer:
        raise ValueError('SSH client IPv4 not detected; refusing to risk lockout')
    if address.network.prefixlen == 32:
        raise ValueError('/32 network is not validated; refusing')
    if gateway not in address.network:
        raise ValueError('gateway outside subnet is not validated; refusing')
    image = args.image.resolve(strict=True)
    with image.open('rb') as f:
        mbr = f.read(512)
    if len(mbr) != 512 or mbr[510:] != b'\x55\xaa':
        raise ValueError('image is not MBR')
    p2 = mbr[462:478]
    start, sectors = struct.unpack_from('<II', p2, 8)
    if not start or not sectors or (start + sectors) * 512 > image.stat().st_size:
        raise ValueError('invalid CHR partition 2')
    ipcmd = f'/ip address add address={address} interface=ether1'
    # Portable equivalent of the owner's RouterOS export. Do not copy the
    # opaque interface ID *4 from another router into a fresh CHR.
    commands = [
        '/ip dhcp-client remove [find]',
        '/interface bridge add name=bridge',
        '/interface ethernet set [find default-name=ether1] disable-running-check=no',
        '/interface list add name=WAN',
        '/interface list add name=LAN',
        '/interface list member add interface=ether1 list=WAN',
        '/interface list member add interface=bridge list=LAN',
        '/ip neighbor discovery-settings set discover-interface-list=!WAN',
        ipcmd,
        f'/ip route add dst-address=0.0.0.0/0 gateway={gateway}',
        '/ip dns set allow-remote-requests=no servers=8.8.8.8,8.8.4.4',
        '/ipv6 settings set disable-ipv6=yes',
        f'/user set 0 name=admin password="{password}"',
        '/ip service set telnet disabled=yes',
        '/ip service set ftp disabled=yes',
        '/ip service set www disabled=yes',
        '/ip service set api disabled=yes',
        '/ip service set api-ssl disabled=yes',
        '/ip service set winbox disabled=no',
        '/ip service set ssh disabled=no port=22',
    ]
    for item in admin_entries:
        commands.append(f'/ip firewall address-list add address={item} list=L777_admin')
    commands += [
        '/ip firewall filter add action=drop chain=input comment="defconf: drop invalid" connection-state=invalid',
        '/ip firewall filter add action=accept chain=input comment=admin_list_L777 dst-port=8291,22 in-interface-list=WAN protocol=tcp src-address-list=L777_admin',
        '/ip firewall filter add action=accept chain=input comment="defconf: accept established,related,untracked" connection-state=established,related,untracked in-interface-list=WAN',
        '/ip firewall filter add action=accept chain=input comment="defconf: accept ICMP" protocol=icmp',
        '/ip firewall filter add action=drop chain=input comment="defconf: drop all not coming from LAN" in-interface-list=!LAN',
        '/ip firewall filter add action=drop chain=forward comment="defconf: drop invalid" connection-state=invalid',
        '/ip firewall filter add action=accept chain=forward comment="defconf: accept established,related, untracked" connection-state=established,related,untracked',
        '/ip firewall filter add action=drop chain=forward comment="defconf: drop all from WAN not DSTNATed" connection-nat-state=!dstnat connection-state=new in-interface-list=WAN',
        '/ip firewall nat add action=masquerade chain=srcnat out-interface-list=WAN',
        '/system clock set time-zone-name=Europe/Moscow',
        '/system ntp client set enabled=yes',
        '/system ntp client servers add address=time.apple.com',
        '/system ntp client servers add address=time.google.com',
        '/system package update set channel=long-term',
        '/file remove [find name~"autorun"]',
    ]
    autorun = ('\n'.join(commands) + '\n').encode()
    options = f'loop,offset={start * 512},sizelimit={sectors * 512}'
    with tempfile.TemporaryDirectory(prefix='chr-mount-', dir='/dev/shm') as mountpoint:
        run('mount', '-o', options, str(image), mountpoint)
        try:
            rw = pathlib.Path(mountpoint) / 'rw'
            rw.mkdir(exist_ok=True)
            target = rw / 'autorun.scr'
            # The official image may contain a stock autorun.scr. We only
            # modify the RAM-built copy, never the downloaded source image.
            if target.is_symlink() or (target.exists() and not target.is_file()):
                raise ValueError('autorun.scr is not a regular file')
            if target.exists():
                print('Replacing existing autorun.scr in RAM image copy')
            with target.open('wb') as f:
                f.write(autorun)
                f.flush()
                os.fsync(f.fileno())
            run('sync')
        finally:
            run('umount', mountpoint)
        run('mount', '-o', 'ro,' + options, str(image), mountpoint)
        try:
            if (pathlib.Path(mountpoint) / 'rw' / 'autorun.scr').read_bytes() != autorun:
                raise ValueError('autorun verification failed')
        finally:
            run('umount', mountpoint)
    print('autorun.scr written and read-back verified. Password was not printed; keep it securely.')
    print('WARNING: network settings assume CHR ether1 corresponds to Linux ' + dev)


if __name__ == '__main__':
    try:
        main()
    except (ValueError, OSError, subprocess.CalledProcessError) as exc:
        print(f'Error: {exc}', file=sys.stderr)
        sys.exit(1)
