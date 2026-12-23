"""Protocol regressions for the R0806T service panel and background polling."""

import asyncio
import importlib
import types
import unittest
from unittest.mock import patch

from .support import Emulator, client, name, protocol

polling = importlib.import_module(name + ".polling")
service = importlib.import_module(name + ".service_tools")


class Peer(Emulator):
    def __init__(self):
        super().__init__(False)
        self.modules = [protocol.Module(n, "R0806T", "43", n) for n in (1, 2, 3, 4)]
        self.failures = {}
        self.actual = 3
        self.drop_reset = False
        for n in (1, 2, 3, 4):
            self.inputs[n] = [0] * 8
            self.outputs[n] = [0, 0, 0, 1, 0, 1]
            for ch in (1, 2):
                self.configs[n, ch] = self.configs[3, ch]

    def reply(self, command):
        if self.failures.get(command, 0):
            self.failures[command] -= 1
            return "RuleERROR=" + command.split("=")[1].split(",")[0]
        if command.startswith("AT+Discovery=2,"):
            seq = command.split(",")[1]
            body = f"{seq},OK,R0806T;43;{self.actual};APP;MCU;UNKNOWN;0;0;CHAIN1"
            return f"Chain={body}*{protocol.crc16(body):04X}"
        if command.startswith("AT+GetFlags="):
            address = command.split("=")[1].split(",")[0]
            return f"Flags={address},0,{address}"
        if command == "AT+RST=3":
            return None if self.drop_reset else "ResetOK=3"
        if command == "AT+ResetStats=3":
            return "RESET=3,BOOTS=13,SW=1,WDT=0,MCUSR=08,PLANNED=1\rRESET=3,END=1"
        if command == "AT+Info=3":
            return "IOERROR=3,0,1,0\rID=3,FW=43,MODEL=R0806T,MCU=ATmega1284P"
        return super().reply(command)


class DiagnosticsTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.peer = Peer()
        self.c = client.GryfClient(await self.peer.start())
        await self.c.connect()
        self.c.modules = {m.id: m for m in self.peer.modules}
        self.c.store = protocol.StateStore(self.c.modules)
        self.hub = types.SimpleNamespace(wire_gate=asyncio.Lock(), client=self.c)
        self.m = self.c.modules[3]
        self.s = self.c.store.states[3]

    async def asyncTearDown(self):
        await self.c.close()
        await self.peer.stop()

    async def test_audit_and_monitor_are_read_only(self):
        audit = importlib.import_module(name + ".audit")
        original = self.peer.reply

        def reply(command):
            if command.startswith("AT+GetKeyTime="):
                return protocol.csv("KeyTime", 3, int(command.split(",")[1]), 5, 15)[3:]
            return original(command)

        self.peer.reply = reply
        self.c.monitor.start()
        self.c.monitor.receive(b"Name=3,password\rRule=3,secret\rI=3,0,1\rAT+Find=3,xx\r")
        self.assertNotIn("secret", str(self.c.monitor.report()))
        self.assertNotIn("password", str(self.c.monitor.report()))
        await audit.scan(self.hub, [3])
        self.hub.audit_task = None
        row = audit.operation(self.hub, "summary")["modules"][3]
        self.assertEqual(row["read"], 16, row)
        self.assertTrue(row["find"] and row["Discovery"] and row["Info"])
        self.assertEqual(row["keys"], 8)
        self.assertTrue(all(c.startswith(("AT+Find=", "AT+Get", "AT+Discovery=", "AT+Info=", "AT+ResetStats="))
                            for c in self.peer.commands))
        self.assertIsNone(self.peer.saved_rules)
        self.assertTrue(self.c.monitor.metrics(3)["reads"])
        self.assertTrue(self.c.monitor.report(3)["frames"])
        self.c.monitor.stop()
        count = len(self.c.monitor.frames)
        self.c.monitor.receive(b"o=3,1,1,1,1,1,1\r")
        self.assertEqual(count, len(self.c.monitor.frames))

    async def test_backup_before_differential_save(self):
        rule = await self.c.read_rule(3, 1)
        backups = []

        async def save(module, n, previous):
            backups.append((module.id, n, previous))

        self.c.backup_rule = save
        await self.c.write_rule(3, 1, rule, rule)
        self.assertFalse(backups)
        self.assertIsNone(self.peer.saved_rules)
        desired = dict(rule, events=[1] + [0]*7, enabled=1)
        await self.c.write_rule(3, 1, desired, rule)
        self.assertEqual(backups, [(3, 1, rule)])
        self.assertFalse(any(c.startswith(("AT+RulePWM=", "AT+RuleRemote=")) for c in self.peer.commands))
        self.assertIn("AT+GetRule=3,1,4", self.peer.commands[self.peer.commands.index("AT+SaveConfig=3,3")+1:])

    async def test_manual_find_retries_only_read_and_explains_timeout(self):
        self.peer.ignore = "AT+Find=3"
        with patch.object(client, "TIMEOUT", 0.1), self.assertRaisesRegex(
            protocol.ProtocolError, "ID 3 · Find · brak odpowiedzi po 3 próbach"
        ):
            await self.c.protocol_command(3, "Find", [])
        self.assertEqual(self.peer.commands, ["AT+Find=3"] * 3)
        self.peer.ignore = None
        result = await self.c.protocol_command(3, "Find", [])
        self.assertEqual(result["replies"], ["AT+Find=3,43,R0806T"])

    async def test_discovery_fallback_for_rule_reads_never_authorizes_writes(self):
        self.peer.ignore = "AT+Find=3"
        with patch.object(client, "TIMEOUT", 0.1):
            rule = await self.c.read_rule(3, 1)
            self.assertIn("AT+Discovery=2,1", self.peer.commands)
            self.assertIn("AT+GetRule=3,1,4", self.peer.commands)
            self.peer.commands.clear()
            with self.assertRaisesRegex(protocol.ProtocolError, "Niczego nie zapisano"):
                await self.c.write_rule(3, 1, rule, rule)
            self.assertEqual(self.peer.commands, ["AT+Find=3"] * 3)
            self.peer.actual = 11
            with self.assertRaisesRegex(protocol.ProtocolError, "inny moduł"):
                await self.c.read_rule(3, 1)
            self.assertFalse(any(c.startswith("AT+GetRule") for c in self.peer.commands))

    async def test_reply_aliases_and_asynchronous_ioerror(self):
        out = await self.c.protocol_command(3, "GetOut", [])
        self.assertEqual(out["replies"], ["o=3,0,0,0,1,0,1"])
        info = await self.c.protocol_command(3, "Info", [])
        self.assertTrue(info["replies"][0].startswith("ID=3,FW=43,"))
        self.assertEqual(self.c.health[3].uart[0]["tx"], 1)
        self.assertEqual(self.c.health[3].uart[0]["rx"], 0)

    async def test_missing_find_and_outputs_have_distinct_availability(self):
        await self.c.refresh()
        self.peer.commands.clear()
        self.peer.failures = {"AT+Find=3": 3, "AT+GetOut=3": 3}
        await self.c.refresh()
        self.assertTrue(self.s.online)
        self.assertTrue(polling.accessible(self.s, "pwm"))
        self.assertFalse(polling.accessible(self.s, "relay_5"))
        self.assertIsNone(self.s.outputs)
        health = polling.status(self.c, self.m)
        self.assertEqual(health["errors"], 6)
        self.assertEqual(health["groups"]["outputs"], "missing")
        self.assertEqual(health["groups"]["pwm"], "ok")
        self.assertIsNotNone(health["received"])
        self.assertIsNotNone(health["ms"])
        self.assertEqual(self.peer.commands.count("AT+Find=3"), 3)
        self.assertEqual(self.peer.commands[-4:-2], ["AT+Find=3", "AT+GetOut=3"])
        self.assertTrue(all(c.startswith(("AT+Find=", "AT+Get", "AT+Discovery=", "AT+Info=")) for c in self.peer.commands))
        self.assertEqual(self.c.health[3].position_result["id"], 3)
        await self.peer.broadcast("o=3,1,0,1,0,0,1")
        self.assertTrue(polling.accessible(self.s, "relay_5"))
        await self.c.refresh()
        self.assertFalse(self.c.health[3].failed)

    async def test_temperature_does_not_hide_relay(self):
        self.peer.failures = {"AT+GetTemp=3,1,4": 3}
        await self.c.refresh()
        self.assertFalse(polling.accessible(self.s, "thermostat_1"))
        self.assertTrue(polling.accessible(self.s, "thermostat_2"))
        self.assertTrue(polling.accessible(self.s, "relay_3"))
        self.assertEqual(polling.status(self.c, self.m)["groups"]["thermostats"], "partial")

    async def test_retry_success_and_unavailable_recovery(self):
        self.peer.failures = {"AT+Find=3": 1, "AT+GetPWM=3": 2}
        await self.c.refresh()
        self.assertEqual(self.peer.commands.count("AT+Find=3"), 2)
        self.assertEqual(self.peer.commands.count("AT+GetPWM=3"), 3)
        self.assertTrue(self.s.online)
        self.assertFalse(self.c.health[3].failed)
        self.peer.failures = dict.fromkeys((q.command for q in polling.queries(self.m)), 3)
        await self.c.refresh()
        self.assertFalse(self.s.online)
        self.assertIsNone(self.s.pwm)
        self.assertIsNone(self.s.outputs)
        self.peer.failures.clear()
        await self.c.refresh()
        self.assertTrue(self.s.online)
        self.assertFalse(self.c.health[3].failed)

    async def test_error_history_retry_scope_and_redaction(self):
        self.peer.failures = {"AT+Find=3": 1, "AT+GetPWM=3": 3}
        await self.c.refresh()
        failures = self.c.monitor.report(3)["failures"]
        find = [r for r in failures if r["command"] == "AT+Find=3"]
        pwm = [r for r in failures if r["command"] == "AT+GetPWM=3"]
        self.assertEqual(len(find), 1)
        self.assertIs(find[0]["retry_ok"], True)
        self.assertEqual([r["attempt"] for r in pwm], [1, 2, 3])
        self.assertEqual([r["retry_ok"] for r in pwm], [False, False, None])
        self.assertEqual(pwm[0]["reason"], "RuleERROR")
        self.assertLessEqual(pwm[0]["at"], pwm[0]["retry_at"])
        await self.c.refresh()
        self.assertIsNone(pwm[-1]["retry_ok"])
        self.assertEqual(self.c.monitor.report(1)["failures"], [])
        for _ in range(510):
            with self.assertRaises(protocol.ProtocolError), self.c.monitor.track(3, "AT+SetName=3,secret"):
                raise protocol.ProtocolError("secret")
        self.assertEqual(len(self.c.monitor.failures), 500)
        self.assertNotIn("secret", str(self.c.monitor.failures))

    async def test_input_cursor_is_not_a_command(self):
        monitor = self.c.monitor
        monitor.observe(1, [(1, "opened")], None, None)
        first = monitor.input_changes()
        self.assertEqual(first["events"], [])
        await self.peer.broadcast("I=3,0,0,0,0,0,0,0,0")
        await self.peer.broadcast("I=3,0,1,0,0,0,0,0,0")
        await self.peer.broadcast("PS=3,2")
        events = monitor.input_changes(first["epoch"], first["cursor"])["events"]
        self.assertEqual([(e["id"], e["channel"], e["event"]) for e in events],
                         [(3, 2, "closed"), (3, 2, "short_press")])
        self.assertEqual(self.peer.commands, [])
        with self.assertRaises(protocol.ProtocolError):
            monitor.input_changes("old", 0)
        monitor.observe(3, [(2, "opened")] * 130, None, None)
        with self.assertRaises(protocol.ProtocolError):
            monitor.input_changes(first["epoch"], first["cursor"])

    async def test_real_silence_and_spontaneous_report_during_deferred_scan(self):
        real = self.c.request
        self.peer.ignore = "AT+GetOut=3"

        async def limited(cmd, predicate, **kw):
            if cmd == self.peer.ignore:
                kw["timeout"] = 0.1
            if cmd == "AT+Find=4":
                self.assertIsNone(self.s.outputs)
                await self.peer.broadcast("O=3,0,1,0,0,1,0")
            return await real(cmd, predicate, **kw)

        with patch.object(self.c, "request", limited):
            await self.c.refresh()
        self.assertEqual(self.s.outputs, [0, 1, 0, 0, 1, 0])
        self.assertEqual(self.peer.commands.count("AT+GetOut=3"), 2)
        self.assertFalse(self.c.health[3].failed)

    async def test_no_assignment_or_restart_on_mismatch(self):
        self.peer.actual = 11
        with self.assertRaises(protocol.ProtocolError):
            await service.service(self.hub, 3, "restart", True)
        self.assertTrue(self.s.mismatch)
        self.assertFalse(self.s.online)
        self.assertEqual(self.c.health[3].position_result["id"], 11)
        self.assertEqual(self.m.id, 3)
        with self.assertRaises(protocol.ProtocolError):
            await self.c.relay(3, 1, True)
        self.assertEqual(self.peer.commands, ["AT+Discovery=2,1"])
        await self.peer.broadcast("o=3,1,1,1,1,1,1")
        self.assertIsNone(self.s.outputs)
        self.peer.actual = 3
        await service.service(self.hub, 3, "position")
        self.assertFalse(self.s.mismatch)

    async def test_exclusive_and_single_confirmed_restart(self):
        for flag in ("service_active", "recovery_pending"):
            setattr(self.c, flag, True)
            with self.assertRaises(protocol.ProtocolError):
                await service.service(self.hub, 3, "restart", True)
            setattr(self.c, flag, False)
        with self.assertRaises(protocol.ProtocolError):
            await service.service(self.hub, 3, "restart")
        self.assertFalse(self.peer.commands)
        await service.service(self.hub, 3, "restart", True)
        self.assertEqual(self.peer.commands.count("AT+RST=3"), 1)
        self.assertTrue(self.s.online)
        await service.service(self.hub, 3, "history")
        self.assertEqual(self.c.health[3].history[0]["PLANNED"], "1")
        for op in ("outputs", "pwm", "module"):
            await service.service(self.hub, 3, op)
        self.assertFalse(self.hub.wire_gate.locked())

    async def test_reset_without_ack_is_never_replayed(self):
        self.peer.drop_reset = True
        real = self.c.request

        async def short(cmd, predicate, **kw):
            kw["timeout"] = 0.15
            return await real(cmd, predicate, **kw)

        with patch.object(self.c, "request", short), self.assertRaises(protocol.ProtocolError):
            await service.service(self.hub, 3, "restart", True)
        self.assertEqual(self.peer.commands.count("AT+RST=3"), 1)
        self.assertFalse(self.c.connected)
        self.assertFalse(self.hub.wire_gate.locked())
