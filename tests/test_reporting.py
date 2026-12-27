"""GRYF360 reporting contracts with the real client and no device or network access."""

import asyncio
import importlib
import sys
import time
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from .support import client, name, protocol

reporting = importlib.import_module(name + ".reporting")
TOKEN = "a" * 64


class ReportingTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.hass = object()
        self.http = MagicMock()
        self.response = self.http.post.return_value.__aenter__.return_value
        self.response.status = 204
        helper = SimpleNamespace(async_get_clientsession=lambda hass: self.http)
        self.enterContext(patch.dict(sys.modules, {"homeassistant.helpers.aiohttp_client": helper}))
        self.enterContext(patch.object(asyncio, "sleep", AsyncMock()))
        self.client = client.GryfClient({})
        self.client.reader_task = SimpleNamespace(done=lambda: False)
        self.client.writer = SimpleNamespace(is_closing=lambda: False)
        self.client.request = AsyncMock(side_effect=AssertionError("unexpected wire command"))
        self.hub = SimpleNamespace(client=self.client, wire_gate=asyncio.Lock(), task=None)
        self.modules([
            (35, "R0808", "25"),
            (2, "ETH-Mini-GATE", "4"),
            (7, "R0806T-OLD", "4"),
            (18, "LED0812-STM", "1"),
        ])

    def modules(self, modules):
        self.client.modules = {i: protocol.Module(i, m, fw) for i, m, fw in modules}
        self.expected = {i: m.model for i, m in self.client.modules.items()}
        self.client.store = protocol.StateStore(self.client.modules)
        for i, state in self.client.store.states.items():
            state.online = True
            self.client.health[i].success()

    async def report(self, full=True, token=TOKEN):
        return await reporting.report_once(self.hass, self.hub, self.expected, token, full)

    def body(self):
        return self.http.post.call_args.kwargs["json"]

    async def test_minimal_payload_and_heartbeat(self):
        self.client.modules[7].names["input"] = "private label"
        self.client.health[7].history.append("private history")
        self.assertEqual(await self.report(), ("ok", True, True))
        args, kwargs = self.http.post.call_args
        self.assertEqual(args, ("https://retusz.home.pl/gryf360/GRYF360.php",))
        self.assertFalse(kwargs["allow_redirects"])
        self.assertEqual(kwargs["headers"], {"X-Gryf-Token": TOKEN})
        self.assertEqual(self.body(), {"mode": "ok", "modules": [
            {"id": 2, "model": "ETH-Mini-GATE", "fw": "4", "online": True},
            {"id": 7, "model": "R0806T-OLD", "fw": "4", "online": True},
            {"id": 18, "model": "LED0812-STM", "fw": "1", "online": True},
            {"id": 35, "model": "R0808", "fw": "25", "online": True},
        ]})
        self.assertEqual(await self.report(False), ("ok", True, False))
        self.assertEqual(self.body(), {"mode": "ok"})
        self.client.request.assert_not_awaited()

    async def test_single_and_full_chain(self):
        for count in (1, 35):
            self.modules([(i, "R0808", "25") for i in range(1, count + 1)])
            self.assertEqual(await self.report(), ("ok", True, True))
            self.assertEqual(len(self.body()["modules"]), count)
        self.client.request.assert_not_awaited()

    async def test_reject_invalid_binding_or_key_before_io(self):
        for bad in (None, "", "f" * 32, "!" * 64, TOKEN + "\n"):
            self.assertEqual(await self.report(token=bad), ("mismatch", False, False))
        self.client.store.states[7].mismatch = True
        self.assertEqual(await self.report(False), ("mismatch", False, False))
        self.client.store.states[7].mismatch = False
        self.expected[7] = "R0806T"
        self.assertEqual(await self.report(), ("mismatch", False, False))
        del self.expected[7]
        self.assertEqual(await self.report(), ("mismatch", False, False))
        self.http.post.assert_not_called()
        self.client.request.assert_not_awaited()

    async def test_missing_data_does_not_report_outage_or_partial_scan(self):
        health = self.client.health[7]
        for timestamp in (None, time.time() - 150, time.time() + 150):
            health.received = timestamp
            for full in (True, False):
                self.assertEqual(await self.report(full), ("waiting", True, False))
                self.assertEqual(self.body(), {"mode": "ok"})
        self.client.store.states[7].online = False
        self.assertEqual(await self.report(), ("waiting", True, False))
        health.failed.add("identity")
        self.client.modules[7].firmware = "15"
        self.assertEqual(await self.report(), ("ok", True, True))
        self.assertFalse(self.body()["modules"][1]["online"])
        self.assertEqual(len(self.body()["modules"]), 4)
        self.client.request.assert_not_awaited()

    async def test_service_recovery_and_disconnection(self):
        self.client.modules[7].firmware = "15"
        for field in ("service_active", "recovery_pending"):
            setattr(self.client, field, True)
            self.assertEqual(await self.report(), ("maintenance", True, False))
            self.assertEqual(self.body(), {"mode": "maintenance"})
            setattr(self.client, field, False)
        self.client.writer = None
        self.assertEqual(await self.report(), ("down", True, False))
        self.assertEqual(self.body(), {"mode": "down"})
        self.client.request.assert_not_awaited()

    async def test_counters_allowlist_only(self):
        self.client.modules[7].firmware = str(reporting.CATALOG["current_firmware"]["R0806T-OLD"])

        async def receive(command, accept, **kwargs):
            self.assertTrue(self.hub.wire_gate.locked())
            self.assertEqual(command, "AT+ResetStats=7")
            self.assertFalse(kwargs["mutation"])
            for line in (
                "RESET=7,INDEX=0,BOOTS=9,WDT=0,SW=0,STORE=OK",
                "RESET=7,BOOTS=1,WDT=3,SW=0,SW=1,STORE=OK",
                "RESET=7,BOOTS=4294967296,WDT=0,SW=0,STORE=OK",
                "RESET=7,BOOTS=8,WDT=2,SW=1,STORE=OK,OTHER=private",
                "RESET=7,END=1",
            ):
                accept(line)

        self.client.request.side_effect = receive
        self.assertEqual(await self.report(), ("ok", True, True))
        row = self.body()["modules"][1]
        self.assertEqual(row["reset"], "RESET=7,BOOTS=8,WDT=2,SW=1,STORE=OK")
        self.assertNotIn("private", repr(self.body()))
        self.client.request.assert_awaited_once()

    async def test_optional_reads_yield_and_fail_independently(self):
        self.client.modules[7].firmware = "15"
        self.client.modules[35].firmware = "45"
        async with self.client.control_lock:
            self.assertEqual(await self.report(), ("ok", True, True))
        self.client.request.assert_not_awaited()
        self.client.request.side_effect = TimeoutError()
        self.assertEqual(await self.report(), ("ok", True, True))
        self.client.request.assert_awaited_once()
        self.assertTrue(all(m["online"] and "reset" not in m for m in self.body()["modules"]))
        self.assertFalse(self.hub.wire_gate.locked())

    async def test_discard_scan_on_stream_change_or_service_start(self):
        self.client.modules[7].firmware = "15"

        async def replace_stream(*args, **kwargs):
            self.client.writer = SimpleNamespace(is_closing=lambda: False)

        async def start_service(*args, **kwargs):
            self.client.service_active = True

        self.client.request.side_effect = replace_stream
        self.assertEqual(await self.report(), ("waiting", True, False))
        self.assertEqual(self.body(), {"mode": "ok"})
        self.client.request.side_effect = start_service
        self.assertEqual(await self.report(), ("maintenance", True, False))
        self.assertEqual(self.body(), {"mode": "maintenance"})

    async def test_delivery_is_separate_from_scan_no_retry_or_secret_leak(self):
        for code in (200, 302, 401, 503):
            self.response.status = code
            self.assertEqual(await self.report(), ("ok", False, True))
        self.http.post.side_effect = TimeoutError(TOKEN)
        with self.assertNoLogs(level="WARNING"):
            self.assertEqual(await self.report(), ("ok", False, True))
        self.assertEqual(self.http.post.call_count, 5)
        self.http.post.side_effect = asyncio.CancelledError
        with self.assertRaises(asyncio.CancelledError):
            await self.report()
