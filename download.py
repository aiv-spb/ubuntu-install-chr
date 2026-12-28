#!/usr/bin/env python3
"""Read-only CHR preparation wizard. Never writes a block device."""
import argparse
import hashlib
import ipaddress
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import urllib.request
import zipfile
from network import discover

BASE = 'https://download.mikrotik.com/routeros'

def run(*args):
    return subprocess.check_output(args, text=True).strip()

def fetch(url, destination):
    request = urllib.request.Request(url, headers={'User-Agent': 'chr-installer-v2/preview'})
    with urllib.request.urlopen(request, timeout=30) as source, open(destination, 'wb') as target:
        shutil.copyfileobj(source, target)

def prepare_image(version, output):
    if not re.fullmatch(r'\d+\.\d+(?:\.\d+)?', version):
        raise ValueError('Некорректная версия RouterOS')
    output.mkdir(parents=True, exist_ok=True)
    name = f'chr-{version}.img.zip'
    url = f'{BASE}/{version}/{name}'
    checksum = output / (name + '.sha256')
    archive = output / name
    fetch(url + '.sha256', checksum)
    match = re.fullmatch(r'([0-9a-fA-F]{64})\s+\*?' + re.escape(name), checksum.read_text().strip())
    if not match:
        raise ValueError('Некорректный файл контрольной суммы')
    if not archive.exists():
        temp = output / (name + '.part')
        try:
            fetch(url, temp)
            temp.replace(archive)
        finally:
            temp.unlink(missing_ok=True)
    with open(archive, 'rb') as stream:
        digest = hashlib.file_digest(stream, 'sha256').hexdigest()
    if digest.lower() != match.group(1).lower():
        archive.unlink()
        raise ValueError('SHA-256 не совпадает; архив удалён')
    with zipfile.ZipFile(archive) as z:
        images = [i for i in z.infolist() if i.filename == f'chr-{version}.img' and not i.is_dir()]
        if len(images) != 1 or images[0].file_size > 4 * 1024**3:
            raise ValueError('Неожиданное содержимое архива')
        image = output / images[0].filename
        temp = output / (images[0].filename + '.part')
        try:
            with z.open(images[0]) as source, open(temp, 'wb') as target:
                shutil.copyfileobj(source, target)
            temp.replace(image)
        finally:
            temp.unlink(missing_ok=True)
    return image, digest

def main():
    parser = argparse.ArgumentParser(description='CHR: просмотр параметров и проверенная загрузка образа; БЕЗ установки')
    parser.add_argument('--version', help='точная версия с официального сайта MikroTik, например 7.16.1')
    parser.add_argument('--output', type=Path, default=Path.cwd() / 'chr-downloads')
    args = parser.parse_args()
    print('╭──────────────────────────────────────────╮')
    print('│ MikroTik CHR · подготовка (без установки) │')
    print('╰──────────────────────────────────────────╯')
    if platform.machine() != 'x86_64':
        sys.exit('Требуется x86_64')
    mode = 'UEFI' if Path('/sys/firmware/efi').is_dir() else 'BIOS'
    print(f'Режим загрузки Ubuntu: {mode}')
    client = os.environ.get('SSH_CLIENT', '').split()
    discovered = None
    if client:
        client_ip = str(ipaddress.ip_address(client[0]))
        print(f'SSH-клиент: {client_ip}')
        try:
            discovered = discover(client_ip)
            print(f'Предполагаемая сеть: {discovered}')
        except (ValueError, subprocess.CalledProcessError) as error:
            print(f'Сеть требует ручной проверки: {error}')
    else:
        print('SSH-клиент не обнаружен; сеть потребуется указать вручную.')
    if shutil.which('ip'):
        print('Адреса Ubuntu (включая IPv6 для просмотра):')
        print(run('ip', '-brief', 'address'))
        print('Маршруты IPv4:')
        print(run('ip', '-4', 'route'))
    print('IPv6 в CHR не настраивается и будет выключен.')
    if args.version:
        image, digest = prepare_image(args.version, args.output)
        print(f'Официальный образ: {image}; SHA-256 архива: {digest}')
    print('Диск не изменён. Конфигурация CHR не применялась.')

if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, zipfile.BadZipFile) as error:
        sys.exit(f'Ошибка подготовки: {error}')
