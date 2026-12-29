"""Import isolated branches, never connect to a module or write a config entry."""

import copy
import importlib
import json
import unittest
from types import SimpleNamespace

from .support import name as package_name
from .support import protocol as p

plan_import = importlib.import_module(package_name + ".project_branches").plan_import
MINI = "ETH-Mini-0404T"
ETH = "ETH0606T"
MAC = "02:22:33:44:55:AA"
OTHER = "02:22:33:44:55:BB"


def connection(title, models, host=None, mac=None):
    data = {"connection": "serial", "device": "/dev/ttyUSB0"}
    if host:
        data = {"connection": "ethernet", "host": host, "port": 5000}
    entry = SimpleNamespace(title=title, data=data, options={"gateway_mac": mac})
    modules = {i: p.Module(i, model, "46") for i, model in enumerate(models, 1)}
    client = SimpleNamespace(modules=modules, gateway_mac=mac)
    return entry, SimpleNamespace(client=client)


class ProjectBranchesTests(unittest.TestCase):
    def setUp(self):
        self.entries = {
            "usb": connection("USB", ["R0806T", "S0804"]),
            "mini": connection("Mini", [MINI, "R0806T"], "192.168.1.211", MAC.lower()),
            "eth": connection("ETH", [ETH, "LED0812-STM"], "192.168.1.212", OTHER),
        }
        self.project = {
            "schemaVersion": 2, "roomGroups": [{"id": "k", "name": "Kuchnia", "icon": "🍳"}],
            "branches": [
                {"id": "a", "name": "Piętro", "connection": {"mode": "RTI", "rtiKey": "SECRET"},
                 "devices": [
                     {"id": 1, "model": "R0806T", "name": "Piec", "pwmName": "Lampy",
                      "regulatorNames": ["Woda", "Dom"], "thermostatGroups": {"2": "k"},
                      "pwmGroup": "k", "configuration": {"rules": ["SECRET"]}},
                     {"id": 2, "model": "S0804", "outputNames": ["Okno", "B", "C", "D"],
                      "outputGroups": {"1": "k"}}]},
                {"id": "b", "name": "Parter · Mini",
                 "connection": {"mode": "TCP", "host": "192.168.1.210", "tcpPort": 5002,
                                "gateway": {"model": MINI, "mac": MAC, "host": "192.168.1.210", "port": 5002}},
                 "devices": [
                     {"id": 1, "model": MINI, "name": "Mini", "inputNames": [], "regulatorNames": [],
                      "temperatureNames": ["Sonda 1", "Kuchnia", "Sonda 3", "Sonda 4"],
                      "outputNames": ["A", "B", "C", "D"], "outputGroups": {"4": "k"}},
                     {"id": 2, "model": "R0806T", "name": "Pompa", "inputGroups": {"2": "k"}}]},
                {"id": "c", "name": "Ogród",
                 "connection": {"mode": "TCP", "host": "192.168.1.212", "tcpPort": 5002},
                 "devices": [
                     {"id": 1, "model": ETH, "temperatureNames": ["Woda"] * 5},
                     {"id": 2, "model": "LED0812-STM", "outputNames": ["LED"] * 12,
                      "outputGroups": {"12": "k"}}]},
            ],
        }
        self.mapping = {"a": "usb"}
        self.branches = self.project["branches"]

    def test_preview_partial_then_manual_completion_without_mutation(self):
        old = copy.deepcopy((self.project, self.entries))
        pending = plan_import(self.project, self.entries)
        self.assertFalse(pending.preview["ready"])
        self.assertEqual((pending.updates, pending.titles), ({}, {}))
        a, b, c = pending.preview["branches"]
        self.assertEqual((a["entry"], a["candidates"]), (None, ["usb"]))
        self.assertEqual(b["entry"], "mini")  # MAC survives a change of IP.
        self.assertEqual(c["entry"], "eth")  # Windows and HA use different ports.
        plan = plan_import(self.project, self.entries, self.mapping)
        self.assertTrue(plan.preview["ready"])
        self.assertEqual(plan.titles, {"usb": "Piętro", "mini": "Parter · Mini", "eth": "Ogród"})
        self.assertNotIn("SECRET", json.dumps([plan.preview, plan.updates, plan.titles]))
        self.assertEqual((self.project, self.entries), old)
        self.assertFalse(self.entries["mini"][1].client.modules[1].names)
        self.assertEqual(plan.preview["count"], 35)
        self.assertEqual([x["modules"] for x in plan.preview["branches"]], [2, 2, 2])

    def test_channel_names_and_room_assignments_are_scoped_by_branch(self):
        result = plan_import(self.project, self.entries, self.mapping).updates
        usb, mini, eth = (result[k] for k in ("usb", "mini", "eth"))
        self.assertEqual(usb["1"]["names"]["thermostat_2"], "Dom")
        self.assertEqual(mini["1"]["names"]["temperature_2"], "Kuchnia")
        self.assertEqual(eth["1"]["names"]["temperature_5"], "Woda")
        self.assertEqual(eth["2"]["names"]["led_12"], "LED")
        for record, channel in [(usb["1"], "pwm"), (usb["1"], "thermostat_2"),
                                (usb["2"], "cover_1"), (mini["1"], "relay_4"),
                                (mini["2"], "input_2"), (eth["2"], "led_12")]:
            self.assertEqual(record["groups"][channel], self.project["roomGroups"][0])
            self.assertNotIn("configuration", record)

    def test_case_insensitive_sanitized_fields_and_legacy_mini(self):
        self.branches[1]["devices"][0]["model"] = "ETH-Mini-GATE"
        normalized = json.loads(json.dumps(self.project),
                                object_hook=lambda obj: {k.lower(): v for k, v in obj.items()})
        plan = plan_import(normalized, self.entries, self.mapping)
        self.assertEqual(plan.updates["mini"]["1"]["model"], MINI)

    def test_schema_one_partial_import_does_not_change_entry_title(self):
        legacy = {"devices": [{"id": 1, "model": "R0806T", "name": "Stary"}]}
        for project in (legacy, dict(legacy, schemaVersion=1)):
            plan = plan_import(project, self.entries, {"legacy": "usb"})
            self.assertTrue(plan.preview["ready"])
            self.assertEqual(plan.titles, {})
            self.assertEqual(plan.updates, {"usb": {"1": {
                "model": "R0806T", "names": {"module": "Stary"}}}})

    def test_duplicate_assignment_and_name_collision(self):
        self.branches[1] = dict(self.branches[0], id="b", name="Nowa gałąź")
        plan = plan_import(self.project, self.entries, {"a": "usb", "b": "usb"})
        self.assertFalse(plan.preview["ready"])
        self.assertFalse(plan.updates)
        self.entries["spare"] = connection(" PIĘTRO ", ["R0806T", "S0804"])
        plan = plan_import(self.project, self.entries, {"a": "usb", "b": "spare"})
        self.assertTrue(plan.preview["ready"])  # Existing entry will also be renamed.
        self.entries["another"] = connection("PIĘTRO", ["R0808"])
        plan = plan_import(self.project, self.entries, {"a": "usb", "b": "spare"})
        self.assertFalse(plan.preview["ready"])
        self.assertFalse(plan.titles)
        self.assertIn("Nazwa", plan.preview["branches"][0]["reason"])

    def test_missing_entry_explains_what_to_do(self):
        del self.entries["eth"]
        plan = plan_import(self.project, self.entries, self.mapping)
        self.assertFalse(plan.preview["ready"])
        self.assertIn("Dodaj wpis", plan.preview["branches"][2]["reason"])
        self.assertEqual(plan.updates, {})

    def test_changed_mac_or_incorrect_model_does_not_match_even_by_ip(self):
        connection_data = self.branches[1]["connection"]
        connection_data["host"] = connection_data["gateway"]["host"] = "192.168.1.211"
        self.entries["mini"][1].client.gateway_mac = OTHER
        plan = plan_import(self.project, self.entries, self.mapping)
        self.assertEqual(plan.preview["branches"][1]["candidates"], [])
        with self.assertRaises(p.ProtocolError):
            plan_import(self.project, self.entries, {"a": "usb", "b": "mini"})
        self.entries["mini"][1].client.gateway_mac = MAC
        self.entries["mini"][0].options["gateway_model"] = ETH
        self.assertFalse(plan_import(self.project, self.entries, self.mapping).preview["ready"])

    def test_mac_unknown_requires_manual_confirmation_and_host_match(self):
        self.entries["mini"] = connection("Mini", [MINI, "R0806T"], "192.168.1.210")
        plan = plan_import(self.project, self.entries, self.mapping)
        self.assertIsNone(plan.preview["branches"][1]["entry"])
        self.assertTrue(plan_import(self.project, self.entries, {"a": "usb", "b": "mini"}).preview["ready"])
        self.entries["mini"][0].options["host"] = "192.168.1.220"
        with self.assertRaises(p.ProtocolError):
            plan_import(self.project, self.entries, {"a": "usb", "b": "mini"})

    def test_ambiguous_ip_does_not_guess_even_with_matching_models(self):
        self.entries["duplicate"] = connection("Other", [ETH, "LED0812-STM"], "192.168.1.212")
        row = plan_import(self.project, self.entries, self.mapping).preview["branches"][2]
        self.assertIsNone(row["entry"])
        self.assertCountEqual(row["candidates"], ["eth", "duplicate"])

    def test_malformed_project_or_mapping_is_rejected(self):
        for bad in [None, {}, {"schemaVersion": 2}, {"schemaVersion": 1, "branches": self.branches},
                    dict(self.project, devices=[]), dict(self.project, connection={}),
                    dict(self.project, schemaVersion=True), dict(self.project, schemaVersion=99),
                    dict(self.project, SchemaVersion=2)]:
            with self.subTest(bad=type(bad)), self.assertRaises(p.ProtocolError):
                plan_import(bad, self.entries)
        for mapping in [[], {"a": 5}, {"unknown": "usb"}, {"a": "missing"}, {"a": "eth"}]:
            with self.subTest(mapping=mapping), self.assertRaises(p.ProtocolError):
                plan_import(self.project, self.entries, mapping)

    def test_duplicates_invalid_group_and_gateway_are_rejected(self):
        for values in [
            {"id": "A"}, {"name": " piętro "}, {"connection": self.branches[2]["connection"]},
            {"devices": []}, {"devices": self.branches[1]["devices"] * 2},
            {"devices": [{"model": MINI, "id": 2}]},
            {"devices": [{"model": MINI, "id": 1, "outputGroups": {"1": ["k"]}}]},
            {"devices": [{"model": MINI, "id": 1, "temperatureNames": ["missing"]}]},
            {"connection": {"mode": "TCP", "host": "host", "gateway": {"mac": MAC, "model": ETH}}},
        ]:
            with self.subTest(values=values), self.assertRaises(p.ProtocolError):
                project = copy.deepcopy(self.project)
                project["branches"][1].update(values)
                plan_import(project, self.entries, self.mapping)
