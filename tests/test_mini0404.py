"""ETH Mini branch discovery, feedback and sensor reads on an isolated loopback peer."""

import importlib
import unittest

from .support import Emulator
from .support import client as c
from .support import protocol as p

commands = importlib.import_module("gryfsmart_wire_test.commands")
labels = importlib.import_module("gryfsmart_wire_test.project_names")
polling = importlib.import_module("gryfsmart_wire_test.polling")

PROFILES = (("ETH-Mini-0404T", "10"), ("ETH-Mini-GATE", "9"), ("ETH-Mini-4T", "1"))


class MiniEmulator(Emulator):
    def __init__(self, model="ETH-Mini-0404T", version="10"):
        super().__init__()
        self.modules = [p.Module(1, model, version), self.modules[1]]
        self.outputs[1] = [0, 1, 0, 0]
        self.samples = {1: -13, 2: 0, 3: 215}

    def reply(self, command):
        if command.startswith("AT+ReadTemp=1,"):
            address, ch = p.checked(command.partition("=")[2])
            assert address == 1
            if ch not in self.samples:
                return "RuleERROR=1"
            return f"T=1,{ch},{self.samples[ch]}"
        if command.startswith("AT+SetOut=1,") and len(command.split(",")) != 5:
            return "RuleERROR=1"
        return super().reply(command)


class MiniTests(unittest.IsolatedAsyncioTestCase):
    def test_exact_profiles_and_unsupported_channels(self):
        for model, version in PROFILES:
            m = p.find(f"AT+Find=1,{version},{model}")
            self.assertTrue(m.gateway and m.mini_io and m.transparent)
            self.assertEqual(m.display_model, "ETH Mini 0404T")
            self.assertEqual(m.registry_model, "ETH-Mini-GATE")
            self.assertEqual((m.inputs, m.outputs, m.temperatures, m.thermostats), (0, 4, 4, 0))
            self.assertFalse(m.pwm or m.shutters or m.flags)
            with self.assertRaises(p.ProtocolError):
                p.Module(2, model, version)
            self.assertEqual(commands.build(m, "GetOut", [])[0], "AT+GetOut=1")
            self.assertEqual(commands.build(m, "ReadTemp", [4])[0], "AT+ReadTemp=1,4,5")
            self.assertEqual(commands.build(m, "SetOut", [0, 0, 0, 3])[0], "AT+SetOut=1,0,0,0,3")
            self.assertEqual(commands.build(m, "Pulse", [4, 10, 0])[0], "AT+Pulse=1,4,10,0")
            for name, args in (("GetInputs", []), ("ReadTemp", [5]), ("SetOut", [0] * 6),
                               ("SetOut", [0, 0, 4, 0]), ("Pulse", [5, 1]), ("SaveConfig", [])):
                with self.assertRaises(p.ProtocolError):
                    commands.build(m, name, args)
        with self.assertRaises(p.IncompatibleFirmware):
            p.find("AT+Find=1,9,ETH-Mini-0404T")

    def test_existing_outputs_do_not_require_new_readtemp_firmware(self):
        for model, version in (("R0806T", 39), ("ETH0606T", 37)):
            old = p.Module(1, model, str(version))
            self.assertEqual(commands.build(old, "GetOut", [])[0], "AT+GetOut=1")
            with self.assertRaises(p.ProtocolError):
                commands.build(old, "ReadTemp", [1])
            current = p.Module(1, model, str(version + 1))
            self.assertEqual(commands.build(current, "ReadTemp", [1])[0], "AT+ReadTemp=1,1,2")

    def test_legacy_transport_and_label_migration(self):
        for version in ("1", "4", "8"):
            old = p.Module(1, "ETH-Mini-GATE", version)
            self.assertTrue(old.gateway)
            self.assertEqual((old.outputs, old.temperatures), (0, 0))
            self.assertEqual([q.command for q in polling.queries(old)], ["AT+Find=1"])
            with self.assertRaises(p.ProtocolError):
                commands.build(old, "GetOut", [])
        current = p.Module(1, "ETH-Mini-0404T", "10")
        for model, _version in PROFILES:
            project = {"devices": [{"id": 1, "model": model, "inputNames": [],
                                    "outputNames": ["A", "B", "C", "D"],
                                    "temperatureNames": ["Salon", "WC", "Łazienka", "Pokój"]}]}
            settings = labels.project_labels(project, {1: current})
            settings["1"]["model"] = model
            labels.apply_labels({1: current}, settings)
            self.assertEqual((current.names["relay_4"], current.names["temperature_3"]), ("D", "Łazienka"))
        self.assertFalse(current.labels_match("ETH0606T"))

    async def test_new_and_legacy_branches(self):
        for profile in PROFILES:
            emulator = MiniEmulator(*profile)
            client = c.GryfClient(await emulator.start())
            try:
                await client.connect()
                modules = await client.discover()
                self.assertEqual(list(modules), [1, 2])
                self.assertEqual(modules[2].position, 1)
                self.assertNotIn("AT+Net=1", emulator.commands)
                self.assertFalse(any("Search" in cmd for cmd in emulator.commands))
                await client.read_module(modules[1])
                state = client.store.states[1]
                self.assertEqual(state.outputs, [0, 1, 0, 0])
                self.assertEqual({k: v[0] for k, v in state.temperatures.items()}, {1: -1.3, 2: 0, 3: 21.5})
                for ch in range(1, 5):
                    self.assertEqual(emulator.commands.count(f"AT+ReadTemp=1,{ch},{ch + 1}"), 1)
                self.assertFalse(client.health[1].failed)
                self.assertEqual(client.health[1].errors, 0)
                self.assertTrue(state.online)
                await client.relay(1, 4, True)
                self.assertEqual(emulator.commands[-2:], ["AT+SetOut=1,0,0,0,1", "AT+GetOut=1"])
                self.assertEqual(state.outputs, [0, 1, 0, 1])
                await client.relay(1, 4, False)
                await client.relay(2, 8, True)
                self.assertEqual(client.store.states[2].outputs[-1], 1)
                self.assertEqual(state.outputs, [0, 1, 0, 0])
                await emulator.broadcast("T=1,4,250")
                self.assertEqual(state.temperatures[4][0], 25.0)
                await emulator.broadcast("T=1,4,-1270")
                self.assertEqual(sorted(state.temperatures), [1, 2, 3])
                await emulator.broadcast("T=1,2,-0,5")
                self.assertEqual(state.temperatures[2][0], -0.5)
                await emulator.broadcast("T=1,4,190")
                await client.read_module(modules[1])
                self.assertNotIn(4, state.temperatures)
                with self.assertRaises(p.ProtocolError):
                    await client.relay(1, 5, True)
                self.assertFalse(any(cmd.startswith(("AT+GetInputs=1", "AT+NameGet=1")) for cmd in emulator.commands))
            finally:
                await client.close()
                await emulator.stop()
