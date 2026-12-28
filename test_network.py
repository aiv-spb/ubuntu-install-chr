#!/usr/bin/env python3
"""Проверки построения сетевых команд для CHR без доступа к устройствам."""
import importlib.util
import ipaddress
import json
from pathlib import Path
import unittest
from unittest.mock import patch
from types import SimpleNamespace


spec = importlib.util.spec_from_file_location('prepare_autorun', Path(__file__).with_name('prepare-autorun.py'))
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class AddressCommandTests(unittest.TestCase):
    def test_detects_onlink_from_ubuntu_route(self):
        def fake_run(*args, **kwargs):
            if 'route' in args:
                data = [{'dev': 'ens3', 'gateway': '10.0.0.1', 'flags': ['onlink']}]
            else:
                data = [{'addr_info': [{'family': 'inet', 'scope': 'global',
                                        'local': '138.124.42.95', 'prefixlen': 32}]}]
            return SimpleNamespace(stdout=json.dumps(data))
        with patch.object(module, 'run', side_effect=fake_run):
            dev, address, gateway, onlink = module.network()
        self.assertEqual((dev, str(address), str(gateway), onlink),
                         ('ens3', '138.124.42.95/32', '10.0.0.1', True))

    def test_onlink_32(self):
        command = module.address_command(
            ipaddress.ip_interface('138.124.42.95/32'),
            ipaddress.ip_address('10.0.0.1'), True)
        self.assertEqual(command,
                         '/ip address add address=138.124.42.95/32 interface=ether1 network=10.0.0.1')

    def test_32_without_onlink_refused(self):
        with self.assertRaises(ValueError):
            module.address_command(ipaddress.ip_interface('138.124.42.95/32'),
                                   ipaddress.ip_address('10.0.0.1'), False)

    def test_normal_subnet(self):
        command = module.address_command(ipaddress.ip_interface('192.0.2.10/24'),
                                         ipaddress.ip_address('192.0.2.1'), False)
        self.assertEqual(command, '/ip address add address=192.0.2.10/24 interface=ether1')

    def test_off_subnet_without_32_refused(self):
        with self.assertRaises(ValueError):
            module.address_command(ipaddress.ip_interface('192.0.2.10/24'),
                                   ipaddress.ip_address('198.51.100.1'), True)


if __name__ == '__main__':
    unittest.main()
