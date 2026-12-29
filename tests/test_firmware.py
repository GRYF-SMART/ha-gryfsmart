"""HA-initiated downloads, complete images and recovery over the real bridge."""

import asyncio
import hashlib
import json
import unittest

from .firmware_support import boot_fixture, firmware
from .support import protocol


def hex_file(model):
    if model.endswith("-STM"):
        def rec(at, data, kind=0):
            line = bytes([len(data), at >> 8, at & 255, kind]) + data
            return b":" + (line + bytes([-sum(line) & 255])).hex().upper().encode() + b"\n"
        return (rec(0, b"\x08\x00", 4) + rec(0x8000, bytes.fromhex("0000012001830008"))
                + rec(0x8200, f"GRYFSTM1,{model},STM32F103RE,HSE=12000000\0".encode())
                + rec(0x8300, f",MODEL={model},MCU=STM32F103RE,".encode()) + rec(0, b"", 1))
    data = b"\x0c\x94" + f",MODEL={model},MCU={firmware.MCUS[model]},".encode("ascii")
    record = bytes([len(data), 0, 0, 0]) + data
    return (":" + (record + bytes([-sum(record) & 255])).hex().upper() + "\n:00000001FF\n").encode("ascii")


class FirmwareTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        # Full images exercise thousands of socket frames. Keep traceback
        # instrumentation from dominating these transport integration tests.
        asyncio.get_running_loop().set_debug(False)

    def downloader(self, fixture, model, invalid_sha=False):
        data = hex_file(model)
        prefix = f"https://github.com/{firmware.REPOSITORY}/releases/download/test/"
        manifest = {"applications": [{"model": model, "mcu": firmware.MCUS[model].lower(),
                    "clock_hz": 12000000 if model.endswith("-STM") else 11059200 if model.endswith("-OLD") else 18432000,
                    "kind": "application", "version": fixture.latest, "asset": "application.hex",
                    "sha256": "0" * 64 if invalid_sha else hashlib.sha256(data).hexdigest()}]}

        async def download(url, maximum):
            if url.endswith("releases/latest"):
                return json.dumps({"draft": False, "prerelease": False,
                                   "assets": [{"name": name, "browser_download_url": prefix + name}
                                              for name in ("gryfsmart-update.json", "application.hex")]}).encode()
            return json.dumps(manifest).encode() if url.endswith(".json") else data

        return download

    async def test_complete_images_all_models_from_ha(self):
        for model in firmware.LIMITS:
            with self.subTest(model=model):
                fixture = await boot_fixture(model, fast=model.endswith("-STM") or model == "S0804-OLD-1284")
                manager = firmware.FirmwareManager(fixture.hub, self.downloader(fixture, model))
                try:
                    checked = await manager.check(2, "admin")
                    self.assertEqual(fixture.commands, [], "Checking GitHub must not touch the module")
                    await manager.start(checked["token"], "admin", True)
                    await asyncio.wait_for(manager.task, 40)
                    self.assertEqual(manager.state["state"], "done", manager.state)
                    self.assertEqual(fixture.memory, firmware.parse_hex(hex_file(model).decode(), model))
                    self.assertEqual(len(fixture.state["pages"]), firmware.LIMITS[model] // 256)
                    self.assertEqual(fixture.store.data["target"], "")
                    self.assertFalse(fixture.hub.client.recovery_pending)
                    self.assertEqual(fixture.errors, [])
                finally:
                    await manager.stop()
                    await fixture.stop()

    async def test_fast_retry_entire_page_no_fallback(self):
        fixture = await boot_fixture(fast=True, fault="lost-part")
        manager = firmware.FirmwareManager(fixture.hub, self.downloader(fixture, "R0806T"))
        try:
            checked = await manager.check(2, "admin")
            await manager.start(checked["token"], "admin", True)
            await asyncio.wait_for(manager.task, 40)
            self.assertEqual(manager.state["state"], "done", manager.state)
            self.assertEqual(sum(",P,0," in c for c in fixture.commands), 2)
            self.assertTrue(any(c.split(",")[2] == "F" for c in fixture.commands if c.startswith("AT+Chain=")))
            self.assertFalse(any(c.split(",")[2] in ("Z", "D") for c in fixture.commands if c.startswith("AT+Chain=")))
            self.assertEqual(fixture.memory, firmware.parse_hex(hex_file("R0806T").decode(), "R0806T"))
            self.assertEqual(fixture.errors, [])
        finally:
            await manager.stop()
            await fixture.stop()

    async def test_serial_transport_and_lost_write_ack(self):
        fixture = await boot_fixture("S0804-OLD", fault="lost-write", serial_transport=True)
        manager = firmware.FirmwareManager(fixture.hub, self.downloader(fixture, "S0804-OLD"))
        try:
            checked = await manager.check(2, "admin")
            await manager.start(checked["token"], "admin", True)
            await asyncio.wait_for(manager.task, 120)
            self.assertEqual(manager.state["state"], "done", manager.state)
            self.assertEqual(fixture.state["reads"], 8)
            self.assertEqual(fixture.errors, [])
        finally:
            await manager.stop()
            await fixture.stop()

    async def test_disconnect_restart_and_resume_same_module(self):
        fixture = await boot_fixture(fault="disconnect")
        manager = firmware.FirmwareManager(fixture.hub, self.downloader(fixture, "R0806T"))
        try:
            checked = await manager.check(2, "admin")
            await manager.start(checked["token"], "admin", True)
            await asyncio.wait_for(manager.task, 20)
            self.assertEqual(manager.state["state"], "error")
            self.assertEqual(fixture.store.data["target"], "0,R0806T,2")
            restored = await fixture.restart()
            self.assertTrue(restored.client.recovery_pending)
            manager = firmware.FirmwareManager(restored, self.downloader(fixture, "R0806T"))
            checked = await manager.check(2, "admin")
            await manager.start(checked["token"], "admin", True)
            await asyncio.wait_for(manager.task, 40)
            self.assertEqual(manager.state["state"], "done", manager.state)
            self.assertEqual(fixture.store.data["target"], "")
            self.assertEqual(fixture.errors, [])
        finally:
            await manager.stop()
            await fixture.stop()

    async def test_crc_failure_keeps_control_blocked(self):
        fixture = await boot_fixture(fault="bad-crc")
        manager = firmware.FirmwareManager(fixture.hub, self.downloader(fixture, "R0806T"))
        try:
            checked = await manager.check(2, "admin")
            await manager.start(checked["token"], "admin", True)
            await asyncio.wait_for(manager.task, 40)
            self.assertEqual(manager.state["state"], "error")
            self.assertTrue(fixture.hub.client.recovery_pending)
            self.assertFalse(fixture.state["app"])
            self.assertEqual(fixture.errors, [])
        finally:
            await manager.stop()
            await fixture.stop()

    async def test_download_and_confirmation_failures_never_reach_wire(self):
        fixture = await boot_fixture()
        manager = firmware.FirmwareManager(fixture.hub, self.downloader(fixture, "R0806T", invalid_sha=True))
        try:
            with self.assertRaises(protocol.ProtocolError):
                await manager.check(2, "admin")
            self.assertIsNone(manager.prepared)
            manager.download = self.downloader(fixture, "R0806T")
            checked = await manager.check(2, "admin")
            for token, actor, confirmed in [(checked["token"], "other-admin", True),
                                            ("wrong-token", "admin", True), (checked["token"], "admin", False)]:
                with self.assertRaises(protocol.ProtocolError):
                    await manager.start(token, actor, confirmed)
            self.assertEqual(fixture.commands, [])
            self.assertEqual(fixture.store.data, None)
        finally:
            await fixture.stop()

    def test_hex_checksum_overlap_bounds_model_and_reset(self):
        valid = hex_file("R0806T").decode()
        self.assertEqual(len(firmware.parse_hex(valid, "R0806T")), 122880)
        for text, model in [(valid.replace(":00000001FF", ":00000001FE"), "R0806T"),
                            (valid.splitlines()[0] + "\n" + valid, "R0806T"),
                            (valid, "R0808"), (valid.replace(":00000001FF", ""), "R0806T")]:
            with self.subTest(model=model, text=text[:20]), self.assertRaises(protocol.ProtocolError):
                firmware.parse_hex(text, model)
