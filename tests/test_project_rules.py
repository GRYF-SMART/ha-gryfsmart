"""Semantic C# project/wire round trips; no cloud, hardware or HA runtime."""

import copy
import importlib
import unittest

from .support import name, protocol

mapper = importlib.import_module(name + ".project_rules")


def project_rule(module):
    return {
        "enabled": False, "name": "", "events": [0] * module.inputs,
        "localActions": [0] * (module.shutters or module.outputs),
        "localPercent": [0] * (module.shutters or module.outputs),
        "slots": [{"targetId": 0, "type": 0, "data": [0] * 8} for _ in range(module.remote_slots)],
        "pwm": {"action": 0, "percent": 0, "rampTicks": 0},
        "temperature": {"mode": 0, "source": 0, "sensor": 1, "direction": 1,
                        "threshold": 220, "hysteresis": 5, "period": 20,
                        "celsius": 22, "hysteresisCelsius": 0.5, "repeatSeconds": 2},
        "flags": {"mode": 0, "conditions": [], "actions": [0] * 8},
        "schedule": dict.fromkeys(("mode", "event", "weekdays", "year", "month", "day",
                                   "hour", "minute", "second", "offsetMinutes"), 0),
    }


class ProjectRulesTests(unittest.TestCase):
    def setUp(self):
        self.modules = {m.id: m for m in (
            protocol.Module(1, "R0806T", "40"), protocol.Module(2, "R0808", "38"),
            protocol.Module(3, "S0804", "39"), protocol.Module(4, "R0806T", "40"),
            protocol.Module(5, "R0808-STM", "6"), protocol.Module(6, "ETH0606T", "38"),
            protocol.Module(7, "R0806T-OLD", "11"),
        )}
        self.project = {"schemaVersion": 1, "name": "Fixture", "id": "fixture-id",
                        "connection": {"mode": "COM", "port": "fixture", "future": {"x": [1, 2]}},
                        "roomGroups": [{"id": "room1", "name": "Salon"}],
                        "futureExtension": [1, {"opaque": "keep"}], "devices": []}
        for module in self.modules.values():
            rules = [project_rule(module) for _ in range(16)]
            self.project["devices"].append({
                "id": module.id, "model": module.model, "firmware": module.firmware,
                "name": "Nazwa projektu", "basicPrograms": [{"source": "PRINT 1", "extension": 9}],
                "baseline": {"rules": [{"keep": [1, 2, 3]}]}, "inputNames": ["Keep"] * module.inputs,
                "configuration": {"rules": rules, "inputs": [{"shortTicks": 5}],
                                  "astro": {"latitudeE4": 1234}, "extension": {"keep": True}},
            })

    def test_vacant_respects_names_disabled_actions_and_no_space(self):
        self.rule(1, 1)["name"] = "Przyszła scena"
        self.rule(1, 2)["events"][3] = 4
        self.rule(1, 3)["localActions"][0] = 1
        self.rule(1, 4)["pwm"]["rampTicks"] = 10
        self.rule(1, 5)["future"] = True
        self.assertEqual(mapper.first_vacant(self.project, self.modules, 1), 6)
        for n in range(6, 17):
            self.rule(1, n)["enabled"] = True
        with self.assertRaisesRegex(protocol.ProtocolError, "Brak wolnej"):
            mapper.first_vacant(self.project, self.modules, 1)

    def rule(self, module_id=1, number=1, project=None):
        return (project or self.project)["devices"][module_id - 1]["configuration"]["rules"][number - 1]

    def read(self, module_id=1, number=1, **kwargs):
        return mapper.read_rule(self.project, self.modules, module_id, number, **kwargs)

    def test_defaults_match_csharp_and_new_rule_is_disabled(self):
        before = copy.deepcopy(self.project)
        for address in (1, 2, 3, 5, 6):
            wire = self.read(address, 16, new=True)["configuration"]
            self.assertEqual(wire["enabled"], 0)
            self.assertEqual(wire["events"], [0] * self.modules[address].inputs)
            self.assertEqual(wire["positions"], [0] * (self.modules[address].outputs or self.modules[address].shutters))
            if self.modules[address].thermostats:
                self.assertEqual(wire["temperature"], [0, 0, 1, 1, 220, 5, 20])
        self.assertEqual(self.project, before)
        self.assertEqual(self.read(5)["configuration"]["schedule"], [0] * 9 + [720])

    def test_all_slot_types_padding_and_short_wire_values(self):
        cases = [
            (0, 0, []), (1, 3, [7, 40, 0, 0, 0, 0, 0, 0]),
            (2, 4, [1, 2, 3, 0, 0, 0]), (3, 2, [1, 2, 3, 0, 0, 0, 0, 0]),
            (4, 4, [4, 70, 15]), (5, 1, [1, 255, 255, 1]),
            (6, 1, [1, 2, 25, 0, 50, 0, 1, 0]),
        ]
        for kind, target, values in cases:
            with self.subTest(kind=kind):
                entry = self.rule()
                entry["slots"][0] = {"targetId": target, "type": kind,
                                     "data": values + [0] * (8 - len(values)), "extension": {"keep": 3}}
                data = self.read()["configuration"]
                self.assertEqual(data["slots"][0], {"target": target, "type": kind, "data": values})
                changed = mapper.replace_rule(self.project, self.modules, 1, 1, data, "Reguła")
                self.assertEqual(self.rule(project=changed)["slots"][0]["data"], values + [0] * (8 - len(values)))
                self.assertEqual(self.rule(project=changed)["slots"][0]["extension"], {"keep": 3})

    def test_targeted_edit_preserves_every_other_project_value_and_aliases(self):
        entry = self.rule()
        entry["extension"] = {"opaque": [1, {"future": True}]}
        entry["basicProgram"] = 2
        entry["temperature"]["extension"] = "keep"
        before = copy.deepcopy(self.project)
        desired = self.read()["configuration"]
        desired.update(enabled=1, pwm=[4, 70, 15], temperature=[2, 0, 1, 1, -50, 3, 25])
        desired["events"][0] = 4
        desired["actions"][1] = 3
        changed = mapper.replace_rule(self.project, self.modules, 1, 1, desired, "Światło 🟢")
        self.assertEqual(self.project, before)
        replacement = self.rule(project=changed)
        self.assertEqual(replacement["name"], "Światło 🟢")
        self.assertEqual(replacement["basicProgram"], 2)
        self.assertEqual(replacement["extension"], entry["extension"])
        self.assertEqual(replacement["temperature"]["extension"], "keep")
        self.assertEqual([replacement["temperature"][key] for key in ("celsius", "hysteresisCelsius", "repeatSeconds")], [-5, 0.3, 2.5])
        self.assertEqual(mapper.read_rule(changed, self.modules, 1, 1)["configuration"], desired)
        # Compare the complete trees after removing only the one edited rule.
        self.rule(project=changed).clear()
        self.rule(project=before).clear()
        self.assertEqual(changed, before)

    def test_flags_schedule_and_decimal_temperature_round_trip(self):
        entry = self.rule(5)
        entry["flags"] = {"mode": 2, "conditions": [{"number": 2, "on": False, "extension": 4}, {"number": 5, "on": True}], "actions": [1, 2, 3, 0, 0, 0, 0, 0], "extension": "keep"}
        entry["schedule"].update(mode=2, event=1, weekdays=5, offsetMinutes=-30)
        data = self.read(5)["configuration"]
        self.assertEqual(data["flags"], [2, 2, 0, 5, 1, 0, 0, 1, 2, 3, 0, 0, 0, 0, 0])
        self.assertEqual(data["schedule"], [2, 1, 5, 0, 0, 0, 0, 0, 0, 690])
        data["flags"] = [1, 2, 1, 0, 0, 0, 0] + [0] * 8
        data["schedule"][-1] = 750
        changed = mapper.replace_rule(self.project, self.modules, 5, 1, data, "Czas")
        rule = self.rule(5, project=changed)
        self.assertEqual(rule["flags"]["conditions"], [{"number": 2, "on": True, "extension": 4}])
        self.assertEqual(rule["flags"]["extension"], "keep")
        self.assertEqual(rule["schedule"]["offsetMinutes"], 30)
        self.assertEqual(mapper.read_rule(changed, self.modules, 5, 1)["configuration"], data)

    def test_new_rejects_named_drafts_actions_basic_and_extensions(self):
        for key, value in (("name", "Szkic"), ("basicProgram", 1), ("extension", {"future": 1}), ("enabled", True)):
            with self.subTest(key=key):
                entry = self.rule()
                before = copy.deepcopy(entry)
                entry[key] = value
                with self.assertRaises(protocol.ProtocolError):
                    self.read(new=True)
                entry.clear()
                entry.update(before)

    def test_corruption_and_unsupported_fields_never_modify_source(self):
        invalid = [
            lambda p: self.rule(project=p)["slots"][0]["data"].__setitem__(7, 1),
            lambda p: self.rule(project=p)["temperature"].__setitem__("celsius", 21),
            lambda p: self.rule(2, project=p)["pwm"].__setitem__("action", 1),
            lambda p: self.rule(2, project=p)["schedule"].__setitem__("mode", 1),
            lambda p: p["devices"][0].__setitem__("model", "R0808"),
            lambda p: p["devices"].append(copy.deepcopy(p["devices"][0])),
            lambda p: p["devices"][0]["configuration"]["rules"].pop(),
            lambda p: self.rule(project=p).__setitem__("Enabled", True),
        ]
        for index, mutate in enumerate(invalid):
            with self.subTest(index=index):
                project = copy.deepcopy(self.project)
                mutate(project)
                before = copy.deepcopy(project)
                with self.assertRaises(protocol.ProtocolError):
                    mapper.read_rule(project, self.modules, 2 if index in (2, 3) else 1, 1)
                self.assertEqual(project, before)
        with self.assertRaises(protocol.ProtocolError):
            self.read(7)

    def test_pascal_case_keeps_existing_keys_and_optional_fields(self):
        def pascal(value):
            if isinstance(value, dict):
                return {key[0].upper() + key[1:]: pascal(item) for key, item in value.items()}
            return [pascal(item) for item in value] if isinstance(value, list) else value

        source = pascal(self.project)
        data = mapper.read_rule(source, self.modules, 1, 1)["configuration"]
        data["enabled"] = 1
        changed = mapper.replace_rule(source, self.modules, 1, 1, data, "Nowa")
        target = changed["Devices"][0]["Configuration"]["Rules"][0]
        self.assertTrue(target["Enabled"])
        self.assertNotIn("enabled", target)
        self.assertEqual(target["Name"], "Nowa")
