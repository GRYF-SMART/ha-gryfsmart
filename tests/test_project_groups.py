import copy
import importlib
import unittest

from .support import name as package_name
from .support import protocol as p

project_labels = importlib.import_module(package_name + ".project_names").project_labels


class ProjectGroupsTests(unittest.TestCase):
    def test_project_labels_preserve_long_names_without_changing_eeprom_limit(self):
        labels = importlib.import_module(package_name + ".project_names")
        title = "Łazienka Sypialnia Główne"
        project = {"devices": [{"id": 2, "model": "R0806T", "name": title,
                                "outputNames": [title] * 6}]}
        result = project_labels(project, {2: p.Module(2, "R0806T", "40")})
        self.assertEqual(result["2"]["names"]["relay_1"], title)
        self.assertEqual(result["2"]["names"]["module"], title)
        with self.assertRaises(p.ProtocolError):
            labels.name_value(title)
        project["devices"][0]["name"] = "x" * 101
        with self.assertRaises(p.ProtocolError):
            project_labels(project, {2: p.Module(2, "R0806T", "40")})

    def test_gateway_project_sensor_names_do_not_change_eeprom_slot_layout(self):
        labels = importlib.import_module(package_name + ".project_names")
        names = importlib.import_module(package_name + ".names")
        module = p.Module(1, "ETH0606T", "40")
        before_slots = names.keys(module)
        titles = [f"Czujnik {n}" for n in range(1, 6)]
        imported = project_labels({"devices": [{"id": 1, "model": "ETH0606T",
                                                "temperatureNames": titles}]}, {1: module})
        labels.apply_labels({1: module}, imported)
        self.assertEqual(module.names["temperature_5"], "Czujnik 5")
        self.assertEqual(names.keys(module), before_slots)

    def setUp(self):
        self.modules = {2: p.Module(2, "R0806T", "32"), 3: p.Module(3, "S0804", "32")}
        self.project = {"roomGroups": [{"id": "salon", "name": "Salon", "icon": "🛋️"}],
                        "devices": [{"id": 2, "model": "R0806T", "name": "Parter",
                                     "outputGroups": {"1": "salon"}, "inputGroups": {"8": "salon"},
                                     "thermostatGroups": {"2": "salon"}, "pwmGroup": "salon"},
                                    {"id": 3, "model": "S0804", "outputGroups": {"4": "salon"}}]}

    def test_group_keys_and_no_hardware_config(self):
        result = project_labels(self.project, self.modules)
        self.assertEqual(set(result["2"]["groups"]), {"relay_1", "input_8", "thermostat_2", "pwm"})
        self.assertEqual(result["3"]["groups"]["cover_4"]["name"], "Salon")
        self.assertEqual(result["2"]["names"], {"module": "Parter"})
        legacy = copy.deepcopy(self.project)
        del legacy["roomGroups"]
        self.assertNotIn("groups", project_labels(legacy, self.modules)["2"])

    def test_invalid_group_does_not_partially_import(self):
        for value in [{"7": "salon"}, {"1": "missing"}, ["salon"]]:
            bad = copy.deepcopy(self.project)
            bad["devices"][0]["outputGroups"] = value
            with self.assertRaises(p.ProtocolError):
                project_labels(bad, self.modules)
        bad = copy.deepcopy(self.project)
        bad["roomGroups"].append(bad["roomGroups"][0])
        with self.assertRaises(p.ProtocolError):
            project_labels(bad, self.modules)

    def test_removing_assignment_is_explicit(self):
        project = {"roomGroups": [], "devices": [{"id": 2, "model": "R0806T"}]}
        self.assertEqual(project_labels(project, self.modules)["2"]["groups"], {})
