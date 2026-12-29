"""Durable recovery and command/proof validation without physical hardware."""

import copy
import importlib
import unittest

from .support import client, name, protocol

flash = importlib.import_module(name + ".flash")


class MemoryStore:
    def __init__(self):
        self.data = None
        self.fail = False

    async def async_load(self):
        return copy.deepcopy(self.data)

    async def async_save(self, data):
        if self.fail:
            raise OSError("Injected storage failure")
        self.data = copy.deepcopy(data)


class FlashTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.client = client.GryfClient({})
        module = protocol.Module(2, "R0806T", "39", position=1, names={"module": "Test"})
        self.client.modules = {2: module}
        self.store = MemoryStore()
        self.guard = flash.FlashInterlock(self.client, self.store)
        await self.guard.load()

    def chain(self, sequence, op, at=0, data="", hops="0"):
        body = f"{hops},{sequence},{op},{at:X},{data}"
        command = f"AT+Chain={body}*{protocol.crc16(body):04X}"
        self.guard.validate(command)

    def reply(self, sequence, value="DONE", status="OK"):
        body = f"{sequence},{status},{value}"
        self.guard.observe(f"Chain={body}*{protocol.crc16(body):04X}")

    async def complete_proof(self):
        self.chain("1", "B")
        self.reply("1")
        self.chain("2", "B", 0x1E000, "12345678")
        self.reply("2")
        self.chain("3", "C")
        self.reply("3")
        self.chain("4", "X")
        self.reply("4")
        self.guard.validate("AT+Discovery=0,5")
        self.reply("5", "R0806T;40;2;APP;ATmega1284P;v13-chain1-jtag-off;0;0;CHAIN1")
        self.guard.validate("AT+Find=2")
        self.guard.observe("AT+Find=2,40,R0806T")

    async def test_begin_persists_inventory_before_flash_and_restart(self):
        self.assertEqual(await self.guard.control("BEGIN 0,R0806T,2"), "BEGIN")
        self.assertEqual(self.store.data["target"], "0,R0806T,2")
        with self.assertRaises(client.ServiceBusy):
            await self.client.request("AT+Find=0", lambda _: True)
        restored = client.GryfClient({})
        guard = flash.FlashInterlock(restored, self.store)
        await guard.load()
        self.assertTrue(restored.recovery_pending)
        self.assertEqual(restored.modules[2].names, {"module": "Test"})
        self.assertFalse(guard.active)
        with self.assertRaises(protocol.ProtocolError):
            guard.validate("AT+SetOut=2,1,1")
        with self.assertRaises(protocol.ProtocolError):
            await guard.control("BEGIN 1,R0808,3")
        with self.assertRaises(protocol.ProtocolError):
            await guard.control("END")
        self.assertEqual(await guard.control("BEGIN 0,R0806T,2"), "BEGIN")

    async def test_completion_requires_crc_start_and_correlated_identity(self):
        await self.guard.control("BEGIN 0,R0806T,2")
        for invalid in ["AT+BOOT=2", "AT+SetOut=2,1,1"]:
            with self.assertRaises(protocol.ProtocolError):
                self.guard.validate(invalid)
        with self.assertRaises(protocol.ProtocolError):
            self.chain("1", "X")
        with self.assertRaises(protocol.ProtocolError):
            self.chain("1", "B", hops="1")
        await self.complete_proof()
        self.assertEqual(await self.guard.control("END"), "END")
        self.assertFalse(self.client.recovery_pending)
        self.assertEqual(self.store.data["target"], "")

    async def test_forged_delayed_and_failed_replies_do_not_unlock(self):
        await self.guard.control("BEGIN 0,R0806T,2")
        self.chain("1", "B", 0x1E000, "12345678")
        self.reply("1")
        self.chain("2", "C")
        self.reply("2", "IMAGE_CRC", "ERR")
        self.reply("99")
        self.guard.observe("Chain=2,OK,DONE*0000")
        self.assertFalse(self.guard.verified)
        with self.assertRaises(protocol.ProtocolError):
            await self.guard.control("END")
        self.guard.reset_session()
        self.reply("2")
        self.assertFalse(self.guard.verified)
        self.assertTrue(self.client.recovery_pending)

    async def test_storage_failure_leaves_interlock_closed(self):
        self.store.fail = True
        with self.assertRaises(OSError):
            await self.guard.control("BEGIN 0,R0806T,2")
        self.assertTrue(self.client.recovery_pending)
        self.assertFalse(self.guard.active)
        with self.assertRaises(protocol.ProtocolError):
            self.chain("1", "B")

    async def test_end_storage_failure_does_not_clear_durable_target(self):
        await self.guard.control("BEGIN 0,R0806T,2")
        await self.complete_proof()
        self.store.fail = True
        with self.assertRaises(OSError):
            await self.guard.control("END")
        self.assertTrue(self.client.recovery_pending)
        self.assertEqual(self.store.data["target"], "0,R0806T,2")

    async def test_fast_negotiation_guard_and_bounds(self):
        self.assertEqual(await self.guard.control("SUPPORTS CHAIN2"), "SUPPORTS CHAIN2")
        await self.guard.control("BEGIN 0,R0806T,2")
        payload = "A" * 86 + "=="
        with self.assertRaises(protocol.ProtocolError):
            self.chain("1", "P", 0, payload)
        self.chain("2", "Q", 0, flash.PROBE)
        self.reply("2", "CHAIN2")
        with self.assertRaises(protocol.ProtocolError):
            self.chain("3", "P", 0, payload)
        self.chain("4", "B", 0x1E000, "12345678")
        self.reply("4")
        for op, at, arg in [("P", 64, payload), ("P", 0, "A" * 88), ("F", 256, "1100"),
                            ("F", 0x1DF00, "200"), ("P", 0x1E000, payload), ("Q", 0, flash.PROBE)]:
            with self.assertRaises(protocol.ProtocolError):
                self.chain("5", op, at, arg)
        for pos in range(0, 256, 64):
            self.chain("6", "P", pos, payload)
        self.reply("6")
        self.chain("7", "F", 256, "1000")
        self.reply("7")
        await self.guard.control("BEGIN 0,R0806T,2")
        self.assertFalse(self.guard.fast or self.guard.verified or self.guard.image)

    async def test_invalid_flash_boundaries_and_checksum(self):
        await self.guard.control("BEGIN 0,R0806T,2")
        for op, at, data in [("Z", 1, ""), ("W", 0x1E000, ""), ("D", 256, "00" * 32),
                             ("R", 0x1DFF0, "20"), ("E", 1, "1"), ("B", 0x1E000, "BAD")]:
            with self.subTest(op=op, at=at), self.assertRaises(protocol.ProtocolError):
                self.chain("1", op, at, data)
        with self.assertRaises(protocol.ProtocolError):
            self.guard.validate("AT+Chain=0,1,B,0,*0000")

    async def test_new_write_invalidates_previous_crc_and_delayed_proof(self):
        await self.guard.control("BEGIN 0,R0806T,2")
        await self.complete_proof()
        self.chain("6", "Z")
        self.reply("3")
        self.assertFalse(self.guard.verified)
        with self.assertRaises(protocol.ProtocolError):
            await self.guard.control("END")
