"""Cross-model contracts for current firmware, independent of the test peer."""

import importlib
import itertools
import unittest

from .support import protocol as p

commands = importlib.import_module("gryfsmart_wire_test.commands")
rules = importlib.import_module("gryfsmart_wire_test.rules")


def blank(m):
    count = m.shutters or m.outputs
    return {
        "enabled": 1,
        "events": [0] * m.inputs,
        "actions": [0] * count,
        "positions": [0] * count,
        "slots": [{"target": 0, "type": 0, "data": []} for _ in range(m.remote_slots)],
        "pwm": [0, 0, 0] if m.pwm else None,
        "temperature": [0, 0, 1, 0, 220, 5, 20] if m.thermostats else None,
    }


class CompatibilityTests(unittest.TestCase):
    def test_every_released_model_and_address(self):
        for model, version in commands.CATALOG["current_firmware"].items():
            for address in ((1,) if model == "ETH-Mini-0404T" else range(1, 36)):
                m = p.find(f"AT+Find={address},{version},{model}")
                self.assertEqual(m.model, model)
                self.assertTrue(m.transparent)
        self.assertEqual(p.Module(1, "S0804-OLD", "2").remote_slots, 1)
        self.assertFalse(p.Module(1, "R0806T-OLD", "11").pwm)
        self.assertFalse(p.Module(1, "ETH-Mini-GATE", "4").inputs)

    def test_rulepulse_has_no_checksum_at_maximum_duration(self):
        m = p.Module(35, "R0808-STM", "4")
        r = blank(m)
        r["slots"][0] = {"target": 2, "type": 5, "data": [8, 255, 255, 1]}
        self.assertIn("AT+RulePulse=35,1,1,2,8,65535,1", rules.write_plan(m, 1, r))
        wire, _ = commands.build(m, "RulePulse", [1, 1, 2, 8, 65535, 1])
        self.assertEqual(wire, "AT+RulePulse=35,1,1,2,8,65535,1")
        with self.assertRaises(p.ProtocolError):
            commands.build(m, "RulePulse", [1, 1, 2, 8, 65535, 1, 65583])

    def test_zero_hysteresis_and_flags_report_validation(self):
        m = p.Module(1, "R0808-STM", "4")
        state = p.StateStore({1: m})
        self.assertIsNotNone(state.apply("THERM=1,1,1,0,0,0,220,0,0"))
        self.assertIsNotNone(state.apply("Flags=1,129,130"))
        self.assertEqual(state.states[1].flags, 129)
        self.assertIsNone(state.apply("Flags=1,129,129"))
        self.assertEqual(state.states[1].flags, 129)

    def test_addressed_timer_in_all_positions_and_mixed_transit_models(self):
        for middle_model, version in commands.CATALOG["current_firmware"].items():
            if middle_model in ("ETH0606T", *p.MINI_MODELS):
                continue
            for positions in itertools.permutations([1, 2, 3]):
                source = p.Module(3, "R0806T", "39", positions[0])
                middle = p.Module(17, middle_model, str(version), positions[1])
                target = p.Module(35, "R0806T", "39", positions[2])
                r = blank(source)
                r["slots"][0] = {"target": 35, "type": 6, "data": [1, 3, 10, 0, 0, 0, 1, 0]}
                self.assertEqual(
                    rules.validate(source, 1, r, {m.id: m for m in [source, middle, target]}), r
                )

    def test_shutter_actions_and_old_single_slot(self):
        for model, version in [("S0804", "39"), ("S0804-OLD", "2")]:
            m = p.Module(2, model, version)
            for action in (1, 2, 3, 4, 5, 6, 9):
                r = blank(m)
                r["actions"][0] = action
                self.assertEqual(rules.validate(m, 1, r, {2: m}), r)
            r = blank(m)
            r["actions"][0], r["positions"][0] = 8, 15
            if m.old_shutter:
                with self.assertRaises(p.ProtocolError):
                    rules.validate(m, 1, r, {2: m})
            else:
                self.assertEqual(rules.validate(m, 1, r, {2: m}), r)

    def test_schedule_astro_and_rtc_encoding(self):
        m = p.Module(1, "R0808-STM", "4")
        self.assertEqual(commands.build(m, "RTCSet", [1795777200])[0], "AT+RTCSet=1,1795777200")
        wire = commands.build(m, "Astro", [1, 1422297, 2010122, 780, 1, 0])[0]
        self.assertEqual(wire, "AT+Astro=1,1,1422297,2010122,780,1,0,25330")
        commands.validate_schedule([3, 0, 0, 2028, 2, 29, 12, 0, 0, 720])
        for bad in (
            [3, 0, 0, 2026, 2, 29, 12, 0, 0, 720],
            [2, 0, 0, 0, 0, 0, 12, 0, 0, 720],
            [0] * 10,
        ):
            with self.assertRaises(p.ProtocolError):
                commands.validate_schedule(bad)

    def test_service_operations_and_wrong_models_are_blocked(self):
        m = p.Module(1, "R0806T-OLD", "11")
        for name, values in [("PWM", [4, 50]), ("SetFlag", [1, 1]), ("BOOT", []), ("Chain", [])]:
            with self.assertRaises(p.ProtocolError):
                commands.build(m, name, values)
        self.assertEqual(
            commands.build(m, "SetOut", [1, 0, 0, 0, 0, 0])[0], "AT+SetOut=1,1,0,0,0,0,0"
        )
