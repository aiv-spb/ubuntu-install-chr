#!/usr/bin/env python3
"""Записать статический IPv4 и настройки администратора в раздел 2 образа CHR.

Экспериментальный метод /rw/autorun.scr из исходного установщика.
Запускать от root до перезаписи диска Ubuntu.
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
        raise ValueError(f'Ожидался один маршрут по умолчанию IPv4, найдено {len(routes)}')
    dev, gateway = routes[0]['dev'], ipaddress.IPv4Address(routes[0]['gateway'])
    records = json.loads(run('ip', '-4', '-j', 'addr', 'show', 'dev', dev, stdout=subprocess.PIPE, text=True).stdout)
    addresses = [ipaddress.IPv4Interface(f"{a['local']}/{a['prefixlen']}")
                 for r in records for a in r.get('addr_info', []) if a.get('family') == 'inet' and a.get('scope') == 'global']
    if len(addresses) != 1:
        raise ValueError(f'Ожидался один глобальный IPv4-адрес на {dev}, найдено {len(addresses)}')
    return dev, addresses[0], gateway, 'onlink' in routes[0].get('flags', [])


def address_command(address, gateway, onlink):
    """Для /32 явно указать сетевой адрес шлюза только при маршруте onlink."""
    if address.network.prefixlen == 32:
        if not onlink or gateway == address.ip:
            raise ValueError('Для /32 нужен отдельный шлюз и маршрут onlink')
        return f'/ip address add address={address} interface=ether1 network={gateway}'
    if gateway not in address.network:
        raise ValueError('Шлюз вне подсети; установка остановлена')
    return f'/ip address add address={address} interface=ether1'


def ssh_peer():
    # OpenSSH передаёт адрес клиента в переменных сеанса. Не угадываем его
    # по имени узла или внешнему сервису: SSH может идти через NAT/прыжковый узел.
    for key in ('SSH_CONNECTION', 'SSH_CLIENT'):
        fields = os.environ.get(key, '').split()
        if fields:
            try:
                return ipaddress.IPv4Address(fields[0])
            except ipaddress.AddressValueОшибка:
                pass
    return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--image', required=True, type=pathlib.Path)
    parser.add_argument('--network-only', action='store_true', help='показать сеть без изменения образа')
    args = parser.parse_args()
    dev, address, gateway, onlink = network()
    ipcmd = address_command(address, gateway, onlink)
    print(f'Интерфейс Ubuntu: {dev}; IPv4: {address}; gateway: {gateway}; CHR NIC: ether1')
    peer = ssh_peer()
    print(f'SSH-клиент для L777_admin: {peer}' if peer else
          'IP SSH-клиента не найден; установка остановится')
    if args.network_only:
        return
    if os.geteuid() != 0:
        raise ValueError('нужны права root')
    password = getpass.getpass('Пароль администратора CHR (5–64 символа A-Z a-z 0-9 . _ -): ')
    if not re.fullmatch(r'[A-Za-z0-9._-]{5,64}', password):
        raise ValueError('пароль: 5–64 символа A-Z a-z 0-9 . _ -')
    if getpass.getpass('Повтори пароль администратора CHR: ') != password:
        raise ValueError('пароли не совпадают')
    raw_admin = input('Дополнительные IPv4/CIDR для L777_admin (через запятую, можно оставить пустым): ')
    admin_entries = ([str(peer)] if peer else []) + [
        entry.strip() for entry in raw_admin.split(',') if entry.strip()
    ]
    admin_entries = list(dict.fromkeys(admin_entries))
    if not admin_entries:
        raise ValueError('нужен хотя бы один адрес администратора')
    for entry in admin_entries:
        try:
            ipaddress.IPv4Network(entry, strict=False)
        except ValueError as exc:
            raise ValueError(f'некорректный IPv4/CIDR администратора: {entry}') from exc
    if not peer:
        raise ValueError('IPv4 SSH-клиента не найден; отказ во избежание потери доступа')
    image = args.image.resolve(strict=True)
    with image.open('rb') as f:
        mbr = f.read(512)
    if len(mbr) != 512 or mbr[510:] != b'\x55\xaa':
        raise ValueError('образ не содержит MBR')
    p2 = mbr[462:478]
    start, sectors = struct.unpack_from('<II', p2, 8)
    if not start or not sectors or (start + sectors) * 512 > image.stat().st_size:
        raise ValueError('некорректный раздел 2 образа CHR')
    # Переносимый вариант экспорта RouterOS: не переносим непрозрачный ID
    # интерфейса *4 с другого маршрутизатора в новый CHR.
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
        # Оригинальный набор правил firewall с защитой от подбора пароля (прислан пользователем, не сокращать).
        '/ip firewall filter add action=accept chain=input comment=winbox_add_list_L777 dst-port=8291,23,22 in-interface-list=WAN protocol=tcp src-address-list=L777_admin',
        '/ip firewall filter add action=drop chain=input comment="defconf: drop invalid" connection-state=invalid',
        '/ip firewall filter add action=drop chain=forward comment=Drop-Bruteforcers connection-state=new src-address-list=bruteforcer',
        '/ip firewall filter add action=drop chain=input comment=Drop-Bruteforcers connection-state=new src-address-list=bruteforcer',
        '/ip firewall filter add action=jump chain=input connection-state=new dst-port=5060,22,23,53,3389 in-interface-list=WAN jump-target=check-bruteforce protocol=udp',
        '/ip firewall filter add action=jump chain=input connection-state=new dst-port=5060,22,23,53,3389 in-interface-list=WAN jump-target=check-bruteforce protocol=tcp',
        '/ip firewall filter add action=add-src-to-address-list address-list=L1 address-list-timeout=15s chain=input comment=admin_list_L1 in-interface-list=WAN packet-size=428 protocol=icmp',
        '/ip firewall filter add action=add-src-to-address-list address-list=L2 address-list-timeout=15s chain=input comment=admin_list_L2 in-interface-list=WAN packet-size=528 protocol=icmp src-address-list=L1',
        '/ip firewall filter add action=add-src-to-address-list address-list=L777_admin address-list-timeout=30m chain=input comment=admin_list_L777_30m in-interface-list=WAN packet-size=805 protocol=icmp src-address-list=L2',
        '/ip firewall filter add action=accept chain=input comment="defconf: accept established,related,untracked" connection-state=established,related,untracked in-interface-list=WAN',
        '/ip firewall filter add action=accept chain=input comment="defconf: accept ICMP" protocol=icmp',
        '/ip firewall filter add action=drop chain=input comment="defconf: drop all not coming from LAN" in-interface-list=!LAN',
        '/ip firewall filter add action=drop chain=forward comment="defconf: drop invalid" connection-state=invalid',
        '/ip firewall filter add action=accept chain=forward comment="defconf: accept established,related, untracked" connection-state=established,related,untracked',
        '/ip firewall filter add action=drop chain=forward comment="defconf: drop all from WAN not DSTNATed" connection-nat-state=!dstnat connection-state=new in-interface-list=WAN',
        '/ip firewall filter add action=add-src-to-address-list address-list=bruteforce-stage-1 address-list-timeout=1m chain=check-bruteforce',
        '/ip firewall filter add action=add-src-to-address-list address-list=bruteforce-stage-2 address-list-timeout=1m chain=check-bruteforce in-interface-list=WAN src-address-list=bruteforce-stage-1',
        '/ip firewall filter add action=add-src-to-address-list address-list=bruteforce-stage-3 address-list-timeout=1m chain=check-bruteforce in-interface-list=WAN src-address-list=bruteforce-stage-2',
        '/ip firewall filter add action=add-src-to-address-list address-list=bruteforce-stage-4 address-list-timeout=15m chain=check-bruteforce in-interface-list=WAN src-address-list=bruteforce-stage-3',
        '/ip firewall filter add action=add-src-to-address-list address-list=bruteforce-stage-5 address-list-timeout=30m chain=check-bruteforce in-interface-list=WAN src-address-list=bruteforce-stage-4',
        '/ip firewall filter add action=add-src-to-address-list address-list=bruteforcer address-list-timeout=14w2d30m chain=check-bruteforce in-interface-list=WAN src-address-list=bruteforce-stage-5',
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
            # В официальном образе может быть штатный autorun.scr. Меняем
            # только копию образа в RAM, не исходный загруженный файл.
            if target.is_symlink() or (target.exists() and not target.is_file()):
                raise ValueError('autorun.scr не является обычным файлом')
            if target.exists():
                print('Замена autorun.scr в копии образа в RAM')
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
                raise ValueError('проверка записи autorun.scr не прошла')
        finally:
            run('umount', mountpoint)
    print('autorun.scr записан и прочитан обратно. Пароль не выводился; храни его безопасно.')
    print('ВНИМАНИЕ: ожидается, что ether1 в CHR соответствует интерфейсу Ubuntu ' + dev)


if __name__ == '__main__':
    try:
        main()
    except (ValueError, OSError, subprocess.CalledProcessError) as exc:
        print(f'Ошибка: {exc}', file=sys.stderr)
        sys.exit(1)
