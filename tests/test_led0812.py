"""LED0812-STM: mixed buses, channel identity, groups, rule plans and labels."""

import asyncio
import copy
import importlib
import unittest

from .support import Emulator, client, name, protocol
from .test_project_rules import mapper, project_rule

labels = importlib.import_module(name + ".project_names")
rules = importlib.import_module(name + ".rules")


class LedEmulator(Emulator):
    def __init__(self):
        super().__init__()
        self.modules.append(protocol.Module(6, "LED0812-STM", "1"))
        self.inputs[6] = [0] * 8
        self.levels = [0] * 12
        self.memory = [100] * 12

    def reply(self, command):
        op, _, data = command.partition("=")
        if not data.startswith("6,") or op not in ("AT+GetPWM", "AT+PWM", "AT+PWMGroup"):
            return super().reply(command)
        if self.ignore == command:
            return "RuleERROR=6"
        if op == "AT+GetPWM":
            ch = int(data.split(",")[1])
            value = self.levels[ch - 1]
            return f"PWM=6,{ch},{value},{value},{self.memory[ch-1]},0,2000"
        _, ch, action, *rest = protocol.checked(data)
        if op == "AT+PWM":
            value, ticks = rest
            levels = [{1: self.memory[ch - 1], 2: 0, 4: value}[action]]
        else:
            ticks, *levels = rest
            assert action == len(levels)
        assert 0 <= ticks <= 50
        for index, value in enumerate(levels, ch - 1):
            self.levels[index] = value
            if value:
                self.memory[index] = value
        return "RuleOK=6"


class LedClientTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.bus = LedEmulator()
        self.api = client.GryfClient(await self.bus.start())
        await self.api.connect()
        await self.api.discover()
        await self.api.read_module(self.api.modules[6])
        self.state = self.api.store.states[6]

    async def asyncTearDown(self):
        await self.api.close()
        await self.bus.stop()

    async def test_mixed_bus_and_groups(self):
        module = self.api.modules[6]
        self.assertEqual((module.inputs, module.outputs, module.led_channels), (8, 0, 12))
        self.assertFalse(module.flags or module.thermostats or module.pwm)
        self.assertEqual(len(self.state.led), 12)
        self.assertNotIn("AT+GetOut=6", self.bus.commands)
        await self.api.led(6, 12, [65], 20)
        self.assertIn("AT+PWM=6,12,4,65,20,107", self.bus.commands)
        await self.api.led(6, 12, [0])
        await self.api.led(6, 12, [None])
        self.assertEqual(self.state.led[12][0], 65)
        await self.api.led(6, 11, [60, 20])
        await self.api.led(6, 1, [5, 6, 7, 8], 50)
        self.assertIn("AT+PWMGroup=6,11,2,0,60,20,99", self.bus.commands)
        self.assertEqual(self.bus.levels, [5, 6, 7, 8, 0, 0, 0, 0, 0, 0, 60, 20])
        await self.bus.broadcast("PWM=6,9,37,37,70,0,2000")
        self.assertEqual(self.state.led[9][0], 37)
        self.assertIsNone(self.state.pwm)
        await self.api.pwm(3, 73)
        self.assertEqual(self.api.store.states[3].pwm[0], 73)
        await self.bus.broadcast("PWM=6,9,30,70,70,1,2000")
        self.assertTrue(self.api.pwm_tasks)
        await self.api.close()
        self.assertFalse(self.api.pwm_tasks)
        self.assertFalse(self.state.led)
        await self.api.connect()
        await self.api.read_module(module)
        self.assertEqual(self.state.led[12][0], 20)

    async def test_rejection_and_exclusive_access(self):
        before = list(self.bus.commands)
        for args in [(6, 0, [1]), (6, 13, [1]), (6, 2, [10, 0]), (6, 1, [60, 41]),
                     (6, 1, [101]), (6, 2, [True]), (6, 1, [50], 51), (6, 5, [1]*4),
                     (6, 1, [1]*3), (3, 1, [1])]:
            with self.assertRaises(protocol.ProtocolError):
                await self.api.led(*args)
        for raw in ["6,0,0,0,0,0,2000", "6,1,101,0,0,0,2000", "6,1,70,0,0,2,2000",
                    "6,1,1,1,1,0", "3,1,1,1,1,0,2000", "6,13,0,0,0,0,2000"]:
            self.assertIsNone(self.api.store.apply("PWM=" + raw))
        self.api.service_active = True
        with self.assertRaises(client.ServiceBusy):
            await self.api.led(6, 1, [100])
        self.assertEqual(self.bus.commands, before)
        self.api.service_active = False
        self.bus.ignore = "AT+PWM=6,1,4,100,0,111"
        with self.assertRaises(protocol.ProtocolError):
            await asyncio.wait_for(self.api.led(6, 1, [100]), 1)
        self.assertEqual(self.bus.commands.count(self.bus.ignore), 1)
        self.assertEqual(self.state.led[1][0], 0)


class LedRuleTests(unittest.TestCase):
    def setUp(self):
        self.modules = {i: protocol.Module(i, "LED0812-STM", "1") for i in (1, 2)}
        self.modules[3] = protocol.Module(3, "R0806T", "39")
        self.module = self.modules[1]
        rule = project_rule(self.module)
        rule["ledActions"] = [{"action": 0, "percent": 0, "rampTicks": 0, "extra": 7} for _ in range(12)]
        self.project = {"roomGroups": [{"id": "a", "name": "Salon"}], "devices": [{
            "model": self.module.model, "id": 1, "outputNames": [""]*11 + ["Taśma"],
            "outputGroups": {"12": "a"},
            "configuration": {"rules": [copy.deepcopy(rule) for _ in range(16)]}}]}
        self.rule = mapper.read_rule(self.project, self.modules, 1, 16, new=True)["configuration"]

    def test_project_and_plan(self):
        saved = labels.project_labels(self.project, self.modules)
        labels.apply_labels(self.modules, saved)
        self.assertEqual(self.module.names["led_12"], "Taśma")
        self.assertEqual(saved["1"]["groups"]["led_12"]["name"], "Salon")
        self.rule["led"][11] = [5, 100, 50]
        self.rule["slots"][0] = {"target": 2, "type": 7, "data": [12, 4, 33, 5]}
        self.rule["slots"][1] = {"target": 3, "type": 5, "data": [2, 255, 0, 1]}
        changed = mapper.replace_rule(self.project, self.modules, 1, 16, self.rule, "Ogród")
        self.assertEqual(mapper.read_rule(changed, self.modules, 1, 16)["configuration"], self.rule)
        self.assertEqual(changed["devices"][0]["configuration"]["rules"][15]["ledActions"][11]["extra"], 7)
        with self.assertRaises(protocol.ProtocolError):
            mapper.read_rule(changed, self.modules, 1, 16, new=True)
        commands = rules.write_plan(self.module, 16, self.rule)
        self.assertIn(protocol.csv("RuleRemote", 1, 16, 2, 3, 5, 2, 255, 0, 1), commands)
        self.assertIn(protocol.csv("RulePWM", 1, 16, 0, *([0]*33), 5, 100, 50), commands)
        self.assertEqual(commands[-1], protocol.csv("Rule", 1, 16, *([0]*17)))
        self.assertTrue(all(len(c) <= 199 for c in commands))

    def test_invalid_actions(self):
        for target, data in [(1, [1, 1, 0, 0]), (3, [1, 1, 0, 0]), (2, [0, 1, 0, 0]),
                             (2, [12, 1, 1, 0]), (2, [12, 4, 70, 51])]:
            bad = copy.deepcopy(self.rule)
            bad["slots"][0] = {"target": target, "type": 7, "data": data}
            with self.assertRaises(protocol.ProtocolError):
                rules.validate(self.module, 16, bad, self.modules)
        for value in [[], [[0, 0, 0]]*11, [[2, 10, 5]]*12, [[4, 30, 51]]*12]:
            with self.assertRaises(protocol.ProtocolError):
                rules.validate(self.module, 16, dict(self.rule, led=value), self.modules)
