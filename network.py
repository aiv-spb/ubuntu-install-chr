"""Conservative Ubuntu network discovery; never guesses across multiple routes."""
import ipaddress
import json
import subprocess


def command(*argv):
    return json.loads(subprocess.check_output(argv, text=True))


def discover(client_ip):
    client = ipaddress.ip_address(client_ip)
    if client.version != 4:
        raise ValueError('IPv4 SSH-клиент нужен для автоматического определения сети')
    route = command('ip', '-j', '-4', 'route', 'get', client_ip)
    if len(route) != 1 or not route[0].get('dev') or not route[0].get('prefsrc'):
        raise ValueError('Маршрут к SSH-клиенту неоднозначен')
    dev, src = route[0]['dev'], route[0]['prefsrc']
    addresses = [a for link in command('ip', '-j', '-4', 'address', 'show', 'dev', dev)
                 for a in link.get('addr_info', []) if a.get('family') == 'inet' and a.get('local') == src]
    defaults = [r for r in command('ip', '-j', '-4', 'route', 'show', 'default') if r.get('dev') == dev and r.get('gateway')]
    if len(addresses) != 1 or len(defaults) != 1:
        raise ValueError('Адрес или шлюз неоднозначны; нужен ручной ввод')
    ipaddress.ip_interface(f"{src}/{addresses[0]['prefixlen']}")
    ipaddress.ip_address(defaults[0]['gateway'])
    return {'interface': dev, 'address': f"{src}/{addresses[0]['prefixlen']}", 'gateway': defaults[0]['gateway']}
