"""Exercise the real TCP bridge and client against a local module emulator."""

import asyncio
import importlib
import os
import types
import unittest
from unittest.mock import patch

from .support import Emulator, client, name

bridge = importlib.import_module(name + ".bridge")


class BridgeTests(unittest.IsolatedAsyncioTestCase):
    @unittest.skipUnless(os.name == "posix", "POSIX serial advisory locking")
    async def test_real_serial_exclusive_lock_and_reacquire(self):
        import pty

        master, slave = pty.openpty()
        settings = {"connection": "serial", "device": os.ttyname(slave)}
        first, second = client.GryfClient(settings), client.GryfClient(settings)
        try:
            await first.connect()
            self.assertTrue(first.connected)
            with self.assertRaises((client.ConnectionLost, OSError)):
                await second.connect()
            self.assertTrue(first.connected)
            await first.close()
            await second.connect()
            self.assertTrue(second.connected)
        finally:
            await first.close()
            await second.close()
            os.close(slave)
            os.close(master)

    async def asyncSetUp(self):
        self.emulator = Emulator()
        settings = await self.emulator.start()
        settings.update(expert_enabled=True, expert_port=0, expert_id="HA-TEST",
                        expert_key="1234567890abcdef1234567890ABCDEF")
        self.client = client.GryfClient(settings)
        await self.client.connect()
        self.hub = types.SimpleNamespace(client=self.client, wire_gate=asyncio.Lock(),
                                         changed=lambda: None)
        self.bridge = bridge.ExpertBridge(self.hub)
        await self.bridge.start()
        self.port = self.bridge.server.sockets[0].getsockname()[1]
        self.peers = []

    async def asyncTearDown(self):
        await self.bridge.stop()
        for writer in self.peers:
            writer.close()
            await writer.wait_closed()
        await self.client.close()
        await self.emulator.stop()

    async def open(self, key=None):
        reader, writer = await asyncio.open_connection("127.0.0.1", self.port)
        self.peers.append(writer)
        key = key or self.client.settings["expert_key"]
        writer.write(f"GRYFHA/1 HELLO {key} HA-TEST\r".encode())
        await writer.drain()
        return reader, writer, await bridge.ExpertBridge.line(reader)

    async def released(self):
        async with asyncio.timeout(3):
            while self.bridge.owner is not None:
                await asyncio.sleep(0.01)
        self.assertFalse(self.client.service_active)
        self.assertFalse(self.hub.wire_gate.locked())
        # The hub reconnects through exactly this normal client entry point.
        await self.client.connect()
        self.assertEqual((await self.client.identity()).model, "ETH0606T")

    async def test_authentication_exclusivity_and_roundtrip(self):
        _, _, response = await self.open("0" * 32)
        self.assertEqual(response, "ERROR AUTH")
        self.assertTrue(self.client.connected)
        reader, writer, ready = await self.open()
        self.assertTrue(ready.startswith("GRYFHA/1 READY "))
        _, _, response = await self.open()
        self.assertEqual(response, "ERROR BUSY")
        with self.assertRaises(client.ServiceBusy):
            await self.client.request("AT+Find=0", lambda _: True)
        writer.write(b"TX AT+Find=0\rPING\r")
        replies = [await bridge.ExpertBridge.line(reader) for _ in range(2)]
        self.assertIn("PONG", replies)
        self.assertIn("RX AT+Find=1,25,ETH0606T", replies)
        writer.write(b"BYE\r")
        self.assertEqual(await asyncio.wait_for(reader.read(), 3), b"")
        await self.released()
        reader, writer, ready = await self.open()
        self.assertTrue(ready.startswith("GRYFHA/1 READY "))
        writer.close()
        await self.released()

    async def test_forbidden_flash_never_reaches_modules(self):
        for command in ("AT+BOOT=1", "AT+Chain=0,1,W", "AT+flash=1", "BOGUS"):
            with self.subTest(command=command):
                reader, writer, _ = await self.open()
                writer.write(("TX " + command + "\r").encode())
                self.assertEqual(await asyncio.wait_for(reader.read(), 3), b"")
                self.assertNotIn(command, self.emulator.commands)
                await self.released()

    async def test_unload_closes_session_and_releases_gate(self):
        reader, _, _ = await self.open()
        await self.bridge.stop()
        self.assertEqual(await asyncio.wait_for(reader.read(), 3), b"")
        self.assertFalse(self.client.service_active)
        self.assertFalse(self.hub.wire_gate.locked())
        self.assertFalse(self.client.connected)

    async def test_stalled_heartbeat_releases_port(self):
        reader, _, _ = await self.open()
        self.assertEqual(await asyncio.wait_for(reader.read(), 10), b"")
        await self.released()

    async def test_waits_for_current_hub_operation(self):
        await self.hub.wire_gate.acquire()
        pending = asyncio.create_task(self.open())
        await asyncio.sleep(0.05)
        self.assertFalse(pending.done())
        self.assertFalse(self.client.service_active)
        self.hub.wire_gate.release()
        _, writer, ready = await pending
        self.assertTrue(ready.startswith("GRYFHA/1 READY "))
        writer.close()
        await self.released()

    async def test_serial_transport_reopens_after_session(self):
        import serial

        await self.client.close()
        url = f"socket://127.0.0.1:{self.client.settings['port']}"
        self.client.settings.update(connection="serial", device=url)
        opened = []

        def virtual_serial(**settings):
            port = serial.serial_for_url(url, do_not_open=True, **settings)
            opened.append(port)
            return port

        with patch.object(serial, "Serial", virtual_serial):
            await self.client.connect()
            reader, writer, ready = await self.open()
            self.assertTrue(ready.startswith("GRYFHA/1 READY "))
            writer.write(b"TX AT+Find=0\r")
            self.assertEqual(await bridge.ExpertBridge.line(reader), "RX AT+Find=1,25,ETH0606T")
            writer.close()
            await self.released()
            self.assertEqual(len(opened), 3)
            self.assertTrue(all(port.baudrate == 115200 and not port.dtr and not port.rts for port in opened))
