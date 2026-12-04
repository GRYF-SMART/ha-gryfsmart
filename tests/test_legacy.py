"""Validate complete legacy YAML without opening a connection or changing IDs."""

import copy
import importlib
import types
import unittest

from .support import name, protocol

legacy = importlib.import_module(name + ".legacy")


class LegacyTests(unittest.TestCase):
    def setUp(self):
        self.config = {
            "port": "/dev/ttyS0", "module_count": 10,
            "light": [{"id": address * 10 + channel, "name": f"Lampa {address}/{channel}"}
                      for address in range(1, 9) for channel in range(1, 7)
                      if (address, channel) != (1, 2)],
            "output": [{"id": 12, "name": "Zbiornik ogrod"}],
            "cover": [{"id": address * 10 + channel, "name": f"Roleta {address}/{channel}", "time": 300}
                      for address in (9, 10) for channel in range(1, 5)],
            "input": [{"id": address * 10 + channel, "name": f"Przycisk {address}/{channel}"}
                      for address in range(1, 11) for channel in range(1, 9)],
        }

    def test_complete_existing_installation_and_id_encoding(self):
        before = copy.deepcopy(self.config)
        settings = legacy.legacy_settings(self.config)
        self.assertEqual(self.config, before)
        self.assertEqual(settings["connection"], "serial")
        self.assertEqual(settings["device"], "/dev/ttyS0")
        self.assertEqual(len(settings["legacy"]["light"]), 47)
        self.assertEqual(len(settings["legacy"]["cover"]), 8)
        self.assertEqual(len(settings["legacy"]["input"]), 80)
        hub = types.SimpleNamespace(client=types.SimpleNamespace(settings=settings))
        module = protocol.Module(10, "S0804", "39")
        row = legacy.legacy_entity_config(hub, module, "cover", 4)
        self.assertEqual((row["id"], row["module"], row["channel"]), (104, 10, 4))
        self.assertEqual(row["unique_id"], "Roleta 10/4")
        self.assertFalse(row["invert"])

    def test_raw_name_is_the_exact_existing_unique_id(self):
        self.config["light"][0]["name"] = "  Łazienka dół  "
        settings = legacy.legacy_settings(self.config)
        hub = types.SimpleNamespace(client=types.SimpleNamespace(settings=settings))
        module = protocol.Module(1, "R0806T", "40")
        row = legacy.legacy_entity_config(hub, module, "light", 1)
        self.assertEqual(row["unique_id"], "  Łazienka dół  ")
        self.assertIsNone(legacy.legacy_entity_config(hub, module, "light", 2))
        self.assertEqual(legacy.legacy_entity_config(hub, module, "relay", 2)["unique_id"], "Zbiornik ogrod")

    def test_input_polarity_is_distinct_from_legacy_binary_sensor(self):
        self.config["binary_sensor"] = [{"id": 11, "name": "Drzwi", "device_class": "door"}]
        hub = types.SimpleNamespace(client=types.SimpleNamespace(settings=legacy.legacy_settings(self.config)))
        module = protocol.Module(1, "R0806T", "40")
        self.assertFalse(legacy.legacy_entity_config(hub, module, "input", 1)["invert"])
        self.assertTrue(legacy.legacy_entity_config(hub, module, "binary_sensor", 1)["invert"])

    def test_rejects_duplicate_ids_and_duplicate_unique_ids(self):
        for row in [{"id": 11, "name": "Inna lampa"}, {"id": 17, "name": "Lampa 1/1"}]:
            config = copy.deepcopy(self.config)
            config["light"].append(row)
            with self.subTest(row=row), self.assertRaises(ValueError):
                legacy.legacy_settings(config)

    def test_rejects_unknown_features_and_invalid_ranges(self):
        invalid = [dict(self.config, pwm=[{"id": 11, "name": "PWM"}]),
                   dict(self.config, module_count=36), dict(self.config, module_count=True),
                   dict(self.config, port=""), dict(self.config, light=[{"id": 10, "name": "Bad pin"}]),
                   dict(self.config, light=[{"id": 111, "name": "Missing module"}]),
                   dict(self.config, light=[{"id": True, "name": "Bool"}]),
                   dict(self.config, cover=[{"id": 95, "name": "Bad shutter", "time": 300}]),
                   dict(self.config, cover=[{"id": 91, "name": "Missing time"}]),
                   dict(self.config, input=[{"id": 11, "name": "", "unexpected": 1}])]
        for config in invalid:
            with self.subTest(config=config), self.assertRaises(ValueError):
                legacy.legacy_settings(config)

    def test_discovery_must_serve_every_configured_channel(self):
        settings = legacy.legacy_settings(self.config)
        modules = {address: protocol.Module(address, "R0806T" if address < 9 else "S0804", "40")
                   for address in range(1, 11)}
        legacy.validate_legacy_modules(settings, modules)
        del modules[10]
        with self.assertRaises(ValueError):
            legacy.validate_legacy_modules(settings, modules)
        modules[10] = protocol.Module(10, "R0806T", "40")
        with self.assertRaises(ValueError):
            legacy.validate_legacy_modules(settings, modules)
