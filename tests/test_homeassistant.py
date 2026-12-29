"""Real HA config flow, registries, state rendering and entity services."""

import importlib.util
import shutil
import tempfile
import unittest
from pathlib import Path

from .support import Emulator


@unittest.skipUnless(
    importlib.util.find_spec("homeassistant"), "Home Assistant runtime is tested in Linux CI"
)
class HomeAssistantTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        from homeassistant import bootstrap, loader
        from homeassistant.core import HomeAssistant

        self.folder = tempfile.TemporaryDirectory()
        shutil.copytree(
            Path(__file__).resolve().parents[1] / "custom_components",
            Path(self.folder.name) / "custom_components",
            ignore=shutil.ignore_patterns("__pycache__"),
        )
        self.hass = HomeAssistant(self.folder.name)
        self.hass.config.skip_pip = True
        loader.async_setup(self.hass)
        result = await bootstrap.async_from_config_dict(
            {
                "frontend": {},
                "homeassistant": {
                    "latitude": 52,
                    "longitude": 21,
                    "elevation": 100,
                    "unit_system": "metric",
                    "time_zone": "UTC",
                },
            },
            self.hass,
        )
        self.assertIsNotNone(result)
        await self.hass.async_start()
        self.emulator = Emulator()
        self.settings = await self.emulator.start()

    async def asyncTearDown(self):
        for entry in self.hass.config_entries.async_entries("gryfsmart"):
            await self.hass.config_entries.async_unload(entry.entry_id)
        await self.emulator.stop()
        await self.hass.async_stop()
        self.folder.cleanup()

    async def test_gateway_discovery_and_registered_branch_move(self):
        from unittest.mock import AsyncMock, patch

        from homeassistant.data_entry_flow import FlowResultType
        from homeassistant.helpers import device_registry as dr
        from homeassistant.helpers import entity_registry as er

        flows = self.hass.config_entries.flow
        menu = await flows.async_init("gryfsmart", context={"source": "user"})
        from custom_components.gryfsmart import gateways
        from custom_components.gryfsmart.diagnostics import async_get_config_entry_diagnostics

        manager = gateways.manager(self.hass)
        mac = "02:47:52:59:46:01"
        device = gateways.Gateway("ETH0606T", mac, "localhost", self.settings["port"], True)
        with patch.object(manager, "scan", AsyncMock(return_value=[device])):
            choose = await flows.async_configure(menu["flow_id"], {"next_step_id": "detected"})
            confirm = await flows.async_configure(choose["flow_id"], {"gateway": mac})
            self.assertEqual(confirm["step_id"], "confirm_gateway")
            self.assertFalse(self.emulator.commands)
            done = await flows.async_configure(confirm["flow_id"], {"branch_name": "Dom"})
            self.assertEqual(done["type"], FlowResultType.CREATE_ENTRY, done)
            await self.hass.async_block_till_done()
        entry = done["result"]
        self.assertEqual(entry.title, "Dom")
        self.assertEqual(entry.state.value, "loaded")
        self.assertEqual(entry.data["gateway_mac"], mac)
        diag = await async_get_config_entry_diagnostics(self.hass, entry)
        self.assertEqual(diag["connection"]["mac"], mac)
        self.assertTrue(diag["connection"]["connected"])
        devices = dr.async_entries_for_config_entry(dr.async_get(self.hass), entry.entry_id)
        self.assertTrue(any(row.via_device_id for row in devices))

        def identifiers():
            return {(e.unique_id, e.entity_id) for e in er.async_entries_for_config_entry(
                er.async_get(self.hass), entry.entry_id
            )}

        before = identifiers()
        self.assertTrue(before)
        self.assertTrue(await self.hass.config_entries.async_unload(entry.entry_id))
        await self.emulator.stop()
        self.emulator = Emulator()
        new = await self.emulator.start()
        moved = gateways.Gateway("ETH0606T", mac, new["host"], new["port"], True)
        with patch.object(manager, "scan", AsyncMock(return_value=[moved])):
            await manager.offer()
            matches = [f for f in flows.async_progress_by_handler("gryfsmart")
                       if f["step_id"] == "confirm_gateway"]
            self.assertEqual(len(matches), 1)
            self.assertFalse(self.emulator.commands)
            result = await flows.async_configure(matches[0]["flow_id"], {"branch_name": "Dom"})
            self.assertEqual(result["reason"], "ip_updated", result)
            await self.hass.async_block_till_done()
        self.assertEqual(len(self.hass.config_entries.async_entries("gryfsmart")), 1)
        self.assertEqual(entry.state.value, "loaded")
        self.assertEqual(entry.data["port"], new["port"])
        self.assertEqual(before, identifiers())

    async def test_mini0404_entities(self):
        from homeassistant.helpers import entity_registry as er

        from .test_mini0404 import MiniEmulator

        await self.emulator.stop()
        self.emulator = MiniEmulator()
        self.settings = await self.emulator.start()
        flow = await self.hass.config_entries.flow.async_init("gryfsmart", context={"source": "user"})
        flow = await self.hass.config_entries.flow.async_configure(flow["flow_id"], {"next_step_id": "ethernet"})
        flow = await self.hass.config_entries.flow.async_configure(
            flow["flow_id"], {"host": self.settings["host"], "port": self.settings["port"]}
        )
        await self.hass.async_block_till_done()
        registry = er.async_entries_for_config_entry(er.async_get(self.hass), flow["result"].entry_id)
        rows = [e for e in registry if "_ETH-Mini-GATE_1_" in e.unique_id]
        probes = [e for e in rows if e.domain == "sensor" and "_temperature_" in e.unique_id]
        self.assertEqual(len(probes), 4)
        self.assertEqual(sum(e.domain == "switch" for e in rows), 4)
        self.assertFalse(any(e.domain in ("climate", "binary_sensor", "number", "cover") for e in rows))
        t4 = next(e.entity_id for e in probes if e.unique_id.endswith("_temperature_4"))
        self.assertEqual(self.hass.states.get(t4).state, "unavailable")
        relay = next(e.entity_id for e in rows if e.unique_id.endswith("_relay_4"))
        await self.hass.services.async_call("switch", "turn_on", {"entity_id": relay}, blocking=True)
        self.assertEqual(self.hass.states.get(relay).state, "on")
        self.assertIn("AT+SetOut=1,0,0,0,1", self.emulator.commands)

    async def test_led0812_entities(self):
        from homeassistant.helpers import entity_registry as er

        from .test_led0812 import LedEmulator

        await self.emulator.stop()
        self.emulator = LedEmulator()
        self.settings = await self.emulator.start()
        flow = await self.hass.config_entries.flow.async_init("gryfsmart", context={"source": "user"})
        flow = await self.hass.config_entries.flow.async_configure(flow["flow_id"], {"next_step_id": "ethernet"})
        flow = await self.hass.config_entries.flow.async_configure(
            flow["flow_id"], {"host": self.settings["host"], "port": self.settings["port"]}
        )
        await self.hass.async_block_till_done()
        entry = flow["result"]
        registry = er.async_entries_for_config_entry(er.async_get(self.hass), entry.entry_id)
        rows = [e for e in registry if "_LED0812-STM_6_" in e.unique_id]
        self.assertEqual(sum(e.domain == "binary_sensor" for e in rows), 8)
        self.assertEqual(sum(e.domain == "event" for e in rows), 8)
        self.assertFalse(any(e.domain in ("switch", "number", "climate") for e in rows))
        self.assertEqual(sum(e.domain == "light" and not e.disabled_by for e in rows), 12)
        self.assertEqual(sum(e.domain == "light" and bool(e.disabled_by) for e in rows), 7)
        lamp = next(e.entity_id for e in rows if e.unique_id.endswith("_led_12"))
        await self.hass.services.async_call(
            "light", "turn_on", {"entity_id": lamp, "brightness": 128, "transition": 2}, blocking=True
        )
        self.assertEqual(self.hass.states.get(lamp).state, "on")
        self.assertEqual(self.hass.states.get(lamp).attributes["percent"], 50)
        self.assertIn("AT+PWM=6,12,4,50,20,92", self.emulator.commands)
        await self.hass.services.async_call("light", "turn_off", {"entity_id": lamp}, blocking=True)
        self.assertEqual(self.hass.states.get(lamp).state, "off")
        await self.hass.services.async_call("light", "turn_on", {"entity_id": lamp}, blocking=True)
        self.assertEqual(self.emulator.levels[11], 50)

        from custom_components.gryfsmart.light import GryfMix

        hub = entry.runtime_data
        led = hub.client.modules[6]
        rgbw = GryfMix(hub, led, 1, 4)
        await rgbw.async_turn_on(rgbw_color=(255, 0, 0, 128), brightness=204)
        self.assertEqual(self.emulator.levels[:4], [80, 0, 0, 40])
        self.assertEqual(rgbw.rgbw_color, (255, 0, 0, 128))
        cct = GryfMix(hub, led, 11, 2)
        await cct.async_turn_on(color_temp_kelvin=5550, brightness=204)
        self.assertEqual(self.emulator.levels[-2:], [60, 20])
        self.assertEqual(cct.color_temp_kelvin, 5550)
        await cct.async_turn_off()
        await cct.async_turn_on()
        self.assertEqual(self.emulator.levels[-2:], [60, 20])

    async def test_config_flow_entities_events_and_controls(self):
        from homeassistant.data_entry_flow import FlowResultType
        from homeassistant.helpers import entity_registry as er

        flow = await self.hass.config_entries.flow.async_init(
            "gryfsmart", context={"source": "user"}
        )
        self.assertEqual(flow["type"], FlowResultType.MENU)
        self.assertIn("serial", flow["menu_options"])
        flow = await self.hass.config_entries.flow.async_configure(
            flow["flow_id"], {"next_step_id": "ethernet"}
        )
        self.assertEqual(flow["type"], FlowResultType.FORM)
        flow = await self.hass.config_entries.flow.async_configure(
            flow["flow_id"], {"host": self.settings["host"], "port": self.settings["port"]}
        )
        self.assertEqual(flow["type"], FlowResultType.CREATE_ENTRY, flow)
        await self.hass.async_block_till_done()
        entry = flow["result"]
        self.assertEqual(entry.state.value, "loaded")
        registry = er.async_get(self.hass)
        entities = er.async_entries_for_config_entry(registry, entry.entry_id)
        for domain, expected in [
            ("switch", 26),
            ("binary_sensor", 38),
            ("cover", 4),
            ("event", 38),
            ("climate", 4),
            ("sensor", 20),
            ("button", 5),
            ("number", 1),
        ]:
            self.assertEqual(sum(entity.domain == domain for entity in entities), expected, domain)

        import inspect
        from types import SimpleNamespace

        from custom_components.gryfsmart import panel

        self.assertIn("gryfsmart-config", self.hass.data["frontend_panels"])

        class Connection:
            user = SimpleNamespace(
                id="admin-test",
                is_admin=True,
                permissions=SimpleNamespace(check_entity=lambda *args: True),
            )
            result = error = None

            def send_result(self, msg_id, result):
                self.result = result

            def send_error(self, msg_id, code, message):
                self.error = code, message

        firmware_guest = Connection()
        firmware_guest.user = SimpleNamespace(is_admin=False)
        firmware_handler = inspect.unwrap(panel.firmware_command)
        await firmware_handler(self.hass, firmware_guest, {"id": 898, "action": "status", "entry": entry.entry_id})
        self.assertEqual(firmware_guest.error[0], "unauthorized")
        firmware_admin = Connection()
        before_firmware = list(self.emulator.commands)
        await firmware_handler(self.hass, firmware_admin, {"id": 898, "action": "status", "entry": entry.entry_id})
        self.assertEqual(firmware_admin.result["state"], "idle")
        self.assertEqual(self.emulator.commands, before_firmware)
        cloud_handler = inspect.unwrap(panel.cloud_command)
        cloud_admin = Connection()
        before_cloud = list(self.emulator.commands)
        await cloud_handler(self.hass, cloud_admin, {"id": 897, "action": "status"})
        self.assertIsNone(cloud_admin.error)
        self.assertFalse(cloud_admin.result["signed_in"])
        cloud_guest = Connection()
        cloud_guest.user = SimpleNamespace(id="guest", is_admin=False)
        await cloud_handler(self.hass, cloud_guest, {"id": 897, "action": "status"})
        self.assertEqual(cloud_guest.error[0], "unauthorized")
        self.assertEqual(self.emulator.commands, before_cloud)
        self.assertIsNotNone(entry.runtime_data.bridge.local_server)
        self.assertIsNone(entry.runtime_data.bridge.server)
        connection = Connection()
        overview = inspect.unwrap(panel.system_entities_command)
        commands_before = list(self.emulator.commands)
        await overview(self.hass, connection, {"id": 899})
        self.assertIsNone(connection.error)
        self.assertEqual(len(connection.result), len([entity for entity in entities if entity.device_id]))
        self.assertEqual(
            {row["entity_id"].split(".")[0] for row in connection.result},
            {"switch", "cover", "number", "binary_sensor", "event", "climate", "sensor", "button"},
        )
        self.assertEqual({row["module_id"] for row in connection.result}, {1, 2, 3, 4, 5})
        self.assertEqual(self.emulator.commands, commands_before, "Overview must not poll hardware")
        hidden = entities[0].entity_id
        disabled = entities[1].entity_id
        registry.async_update_entity(hidden, hidden_by=er.RegistryEntryHider.USER)
        registry.async_update_entity(disabled, disabled_by=er.RegistryEntryDisabler.USER)
        await overview(self.hass, connection, {"id": 899})
        self.assertNotIn(hidden, {row["entity_id"] for row in connection.result})
        self.assertNotIn(disabled, {row["entity_id"] for row in connection.result})
        registry.async_update_entity(hidden, hidden_by=None)
        registry.async_update_entity(disabled, disabled_by=None)
        guest = Connection()
        guest.user = SimpleNamespace(
            is_admin=False,
            permissions=SimpleNamespace(check_entity=lambda entity_id, _: entity_id == hidden),
        )
        await overview(self.hass, guest, {"id": 899})
        self.assertEqual([row["entity_id"] for row in guest.result], [hidden])
        await inspect.unwrap(panel.refresh_names_command)(self.hass, guest, {"id": 899})
        self.assertEqual(guest.error[0], "unauthorized")

        handler = inspect.unwrap(panel.config_command)
        request = {
            "id": 900,
            "type": "gryfsmart/config",
            "action": "read",
            "entry": entry.entry_id,
            "module": 3,
            "rule": 16,
        }
        await handler(self.hass, connection, request)
        self.assertIsNone(connection.error)
        token = connection.result["token"]
        rule = connection.result["configuration"]
        rule["events"][0] = 4
        rule["enabled"] = 1
        save_request = dict(request, action="save", token=token, configuration=rule)
        await handler(self.hass, connection, save_request)
        self.assertIsNone(connection.error)
        self.assertEqual(self.emulator.saved_rules[3, 16], rule)
        await handler(self.hass, connection, save_request)
        self.assertEqual(connection.error[0], "configuration_error")
        non_admin = Connection()
        non_admin.user = SimpleNamespace(id="guest", is_admin=False)
        await handler(self.hass, non_admin, dict(request, action="modules"))
        self.assertEqual(non_admin.error[0], "unauthorized")

        # The panel explicitly saved above; subsequent controls must not autosave.
        self.emulator.commands.clear()

        def entity_id(suffix):
            return next(
                entity.entity_id for entity in entities if entity.unique_id.endswith(suffix)
            )

        relay = entity_id("_R0808_2_relay_8")
        self.assertEqual(self.hass.states.get(relay).state, "off")
        await self.hass.services.async_call(
            "switch", "turn_on", {"entity_id": relay}, blocking=True
        )
        self.assertEqual(self.hass.states.get(relay).state, "on")
        cover = entity_id("_S0804_4_cover_2")
        self.assertEqual(self.hass.states.get(cover).attributes["current_position"], 50)
        await self.hass.services.async_call(
            "cover", "close_cover", {"entity_id": cover}, blocking=True
        )
        self.assertIn("AT+RolAct=4,2,2,0,8", self.emulator.commands)
        await self.hass.services.async_call(
            "gryfsmart", "shutter_action", {"entity_id": cover, "action": 10, "value": 12}, blocking=True
        )
        self.assertIn("AT+RolAct=4,2,10,12,28", self.emulator.commands)
        climate = entity_id("_R0806T_3_thermostat_1")
        self.assertEqual(self.hass.states.get(climate).state, "off")
        await self.hass.services.async_call(
            "climate", "set_temperature", {"entity_id": climate, "temperature": 23.5}, blocking=True
        )
        await self.hass.services.async_call(
            "climate", "set_hvac_mode", {"entity_id": climate, "hvac_mode": "heat"}, blocking=True
        )
        self.assertEqual(self.hass.states.get(climate).state, "heat")
        self.assertEqual(self.emulator.configs[3, 1].setpoint, 235)
        self.assertEqual(self.emulator.configs[3, 1].outputs, ((0, 2, 1),))
        self.assertEqual(self.hass.states.get(climate).attributes["preset_mode"], "auto")
        for module in entry.runtime_data.client.modules.values():
            if module.thermostats:
                module.firmware = "32"
        for mode, expected in [("on", 2), ("off", 0), ("auto", 1)]:
            await self.hass.services.async_call("climate", "set_preset_mode",
                {"entity_id": climate, "preset_mode": mode}, blocking=True)
            self.assertEqual(self.emulator.configs[3, 1].mode, expected)
            self.assertEqual(self.hass.states.get(climate).attributes["regulator_mode"], mode)
        rename = inspect.unwrap(panel.names_command)
        connection.error = None
        before_names = list(self.emulator.commands)
        await rename(self.hass, connection, {"id": 901, "action": "rename", "entry": entry.entry_id,
                                            "module": 3, "channel": 1, "name": "Podłoga"})
        self.assertIsNone(connection.error)
        self.assertEqual(registry.async_get(climate).original_name, "Podłoga")
        self.assertEqual((await entry.runtime_data.name_store.async_load())["3"]["names"]["thermostat_1"], "Podłoga")
        self.assertEqual(self.emulator.commands, before_names)
        await rename(self.hass, connection, {"id": 903, "action": "import", "entry": entry.entry_id,
            "project": {"roomGroups": [{"id": "salon", "name": "Salon", "icon": "🛋️"}],
                        "devices": [{"id": 3, "model": "R0806T", "outputGroups": {"1": "salon"},
                                     "thermostatGroups": {"1": "salon"}, "pwmGroup": "salon"}]}})
        self.assertIsNone(connection.error)
        saved = await entry.runtime_data.name_store.async_load()
        self.assertEqual(saved["3"]["groups"]["pwm"]["name"], "Salon")
        await rename(self.hass, connection, {"id": 904, "action": "rename", "entry": entry.entry_id,
                                            "module": 3, "channel": 1, "name": "Podłoga"})
        self.assertEqual((await entry.runtime_data.name_store.async_load())["3"]["groups"], saved["3"]["groups"])
        await overview(self.hass, connection, {"id": 905})
        self.assertEqual(next(r for r in connection.result if r["entity_id"] == climate)["group"]["id"], "salon")
        self.assertEqual(self.emulator.commands, before_names)
        await rename(self.hass, guest, {"id": 902, "action": "list"})
        self.assertEqual(guest.error[0], "unauthorized")
        pwm = entity_id("_R0806T_3_pwm")
        self.assertEqual(self.hass.states.get(pwm).state, "0")
        await self.hass.services.async_call(
            "number", "set_value", {"entity_id": pwm, "value": 50}, blocking=True
        )
        await self.hass.async_block_till_done()
        self.assertEqual(float(self.hass.states.get(pwm).state), 50)
        self.assertIn("AT+PWM=3,4,50,15,72", self.emulator.commands)
        await self.emulator.broadcast("PWM=3,20,70,70,1,2000")
        await self.hass.async_block_till_done()
        self.assertEqual(float(self.hass.states.get(pwm).state), 20)
        self.assertEqual(self.hass.states.get(pwm).attributes["target_percent"], 70)

        event = entity_id("_ETH0606T_1_event_1")
        self.assertEqual(self.hass.states.get(event).state, "unknown")
        for frame, event_type in [
            ("I=1,1,0,0,0,0,0", "closed"),
            ("I=1,0,0,0,0,0,0", "opened"),
            ("PS=1,1", "short_press"),
            ("PL=1,1", "long_press"),
        ]:
            await self.emulator.broadcast(frame)
            await self.hass.async_block_till_done()
            self.assertEqual(self.hass.states.get(event).attributes["event_type"], event_type)
        self.assertFalse(any("SaveConfig" in cmd for cmd in self.emulator.commands))
        save = entity_id("_R0806T_3_save")
        await self.hass.services.async_call("button", "press", {"entity_id": save}, blocking=True)
        self.assertIn("AT+SaveConfig=3,3", self.emulator.commands)
        old = entity_id("_R0806T-OLD_5_relay_1")
        self.assertEqual(self.hass.states.get(old).state, "unknown")
        await self.emulator.broadcast("o=5,1,0,0,0,0,0")
        self.assertEqual(self.hass.states.get(old).state, "on")
        await entry.runtime_data.client.close()
        entry.runtime_data.changed()
        self.assertEqual(self.hass.states.get(relay).state, "unavailable")
        hub = entry.runtime_data
        await self.hass.config_entries.async_unload(entry.entry_id)
        await self.hass.async_block_till_done()
        self.assertFalse(hub.client.connected)

    async def test_expert_options_session_resume_and_unload(self):
        import asyncio
        import socket

        flow = await self.hass.config_entries.flow.async_init("gryfsmart", context={"source": "user"})
        flow = await self.hass.config_entries.flow.async_configure(flow["flow_id"], {"next_step_id": "ethernet"})
        flow = await self.hass.config_entries.flow.async_configure(flow["flow_id"],
            {"host": self.settings["host"], "port": self.settings["port"]})
        entry = flow["result"]
        await self.hass.async_block_till_done()
        with socket.socket() as available:
            available.bind(("127.0.0.1", 0))
            port = available.getsockname()[1]
        options = await self.hass.config_entries.options.async_init(entry.entry_id)
        options = await self.hass.config_entries.options.async_configure(options["flow_id"], {"next_step_id": "expert"})
        settings = {"expert_enabled": True, "expert_port": port, "expert_id": "HA-TEST", "expert_key": "a" * 32}
        await self.hass.config_entries.options.async_configure(options["flow_id"], settings)
        await self.hass.async_block_till_done()
        hub = entry.runtime_data
        self.assertEqual(hub.client.settings["host"], self.settings["host"])
        self.assertIsNotNone(hub.bridge.server)
        reader, writer = await asyncio.open_connection("127.0.0.1", port)
        writer.write(("GRYFHA/1 HELLO " + "a" * 32 + " HA-TEST\r").encode())
        self.assertTrue((await hub.bridge.line(reader)).startswith("GRYFHA/1 READY "))
        before = list(self.emulator.commands)
        await asyncio.sleep(1.2)
        self.assertEqual(self.emulator.commands, before)
        writer.write(b"BYE\r")
        self.assertEqual(await asyncio.wait_for(reader.read(), 3), b"")
        writer.close()
        await writer.wait_closed()
        async with asyncio.timeout(10):
            while not hub.client.connected or not all(state.online for state in hub.client.store.states.values()):
                await asyncio.sleep(0.1)
        self.assertFalse(hub.client.service_active)
        self.assertIn("AT+GetOut=1", self.emulator.commands[len(before):])
        reader, writer = await asyncio.open_connection("127.0.0.1", port)
        writer.write(("GRYFHA/1 HELLO " + "a" * 32 + " HA-TEST\r").encode())
        await hub.bridge.line(reader)
        writer.write(b"CTRL 1 BEGIN 0,R0808,2\r")
        self.assertEqual(await hub.bridge.line(reader), "CTRL 1 OK BEGIN")
        await self.hass.config_entries.async_unload(entry.entry_id)
        self.assertEqual(await asyncio.wait_for(reader.read(), 3), b"")
        writer.close()
        await writer.wait_closed()
        self.assertFalse(hub.client.connected)
        self.assertFalse(hub.wire_gate.locked())
        before_restart = list(self.emulator.commands)
        self.assertTrue(await self.hass.config_entries.async_setup(entry.entry_id))
        await self.hass.async_block_till_done()
        recovered = entry.runtime_data
        self.assertTrue(recovered.client.recovery_pending)
        self.assertEqual(recovered.bridge.flash.pending, "0,R0808,2")
        self.assertEqual(len(recovered.client.modules), 5)
        self.assertEqual(self.emulator.commands, before_restart)

    async def test_eeprom_names_and_stable_registry(self):
        from dataclasses import replace

        from homeassistant.helpers import entity_registry as er

        from .support import protocol as wire

        versions = {
            "ETH0606T": "29",
            "R0808": "29",
            "R0806T": "29",
            "S0804": "30",
            "R0806T-OLD": "6",
        }
        self.emulator.modules = [
            replace(m, firmware=versions[m.model]) for m in self.emulator.modules
        ]
        original_reply = self.emulator.reply
        polish = "ĄĆĘŁŃÓŚŹŻąćęłńóśźż"
        content = polish

        def reply(command):
            if command.startswith("AT+NameGet="):
                body = (
                    command[11:] + "," + bytes(128 + polish.index(c) for c in content).hex().upper()
                )
                return f"Name={body},{wire.crc16(body):04X}"
            return original_reply(command)

        self.emulator.reply = reply
        flow = await self.hass.config_entries.flow.async_init(
            "gryfsmart", context={"source": "user"}
        )
        flow = await self.hass.config_entries.flow.async_configure(
            flow["flow_id"], {"next_step_id": "ethernet"}
        )
        flow = await self.hass.config_entries.flow.async_configure(
            flow["flow_id"], {"host": self.settings["host"], "port": self.settings["port"]}
        )
        await self.hass.async_block_till_done()
        entry = flow["result"]
        self.assertEqual(entry.state.value, "loaded")
        registry = er.async_get(self.hass)
        entities = er.async_entries_for_config_entry(registry, entry.entry_id)
        target = next(e for e in entities if e.unique_id.endswith("_R0808_2_input_1"))
        self.assertTrue(
            self.hass.states.get(target.entity_id).attributes["friendly_name"].endswith(polish)
        )
        saved_ids = {e.unique_id: e.entity_id for e in entities}
        registry.async_update_entity(target.entity_id, name="Moja nazwa HA")
        content = "ĄĆ"
        from types import SimpleNamespace

        from homeassistant.helpers import device_registry as dr

        from custom_components.gryfsmart.system import system_entities

        devices = dr.async_get(self.hass)
        devices.async_update_device(target.device_id, name_by_user="Pokój HA")
        import inspect

        from custom_components.gryfsmart.panel import refresh_names_command

        replies = []
        connection = SimpleNamespace(
            user=SimpleNamespace(is_admin=True),
            send_result=lambda _, result: replies.append(result),
            send_error=lambda _, code, message: replies.append((code, message)),
        )
        await inspect.unwrap(refresh_names_command)(self.hass, connection, {"id": 901})
        self.assertEqual(replies, [{"errors": []}])
        await self.hass.async_block_till_done()
        self.assertEqual(registry.async_get(target.entity_id).original_name, content)
        self.assertEqual(devices.async_get(target.device_id).name, content)
        self.assertEqual(devices.async_get(target.device_id).name_by_user, "Pokój HA")
        rows = system_entities(
            self.hass,
            {entry.entry_id: (entry, entry.runtime_data)},
            SimpleNamespace(permissions=SimpleNamespace(check_entity=lambda *args: True)),
        )
        row = next(row for row in rows if row["entity_id"] == target.entity_id)
        self.assertEqual(row["name"], "Moja nazwa HA")
        self.assertEqual(row["module"], "Pokój HA")
        self.assertTrue(
            any(row["section"] == "Temperatury" and row["name"] == content for row in rows)
        )
        await self.hass.config_entries.async_reload(entry.entry_id)
        await self.hass.async_block_till_done()
        self.assertEqual(
            saved_ids,
            {
                e.unique_id: e.entity_id
                for e in er.async_entries_for_config_entry(registry, entry.entry_id)
            },
        )
        self.assertEqual(registry.async_get(target.entity_id).name, "Moja nazwa HA")
        self.assertEqual(entry.runtime_data.client.modules[2].names["input_1"], "ĄĆ")
        self.assertFalse(
            any(c.startswith(("AT+NameSet=", "AT+SaveConfig=")) for c in self.emulator.commands)
        )

    async def test_serial_config_form(self):
        from homeassistant.data_entry_flow import FlowResultType

        flow = await self.hass.config_entries.flow.async_init(
            "gryfsmart", context={"source": "user"}
        )
        flow = await self.hass.config_entries.flow.async_configure(
            flow["flow_id"], {"next_step_id": "serial"}
        )
        self.assertEqual(flow["type"], FlowResultType.FORM)
        self.assertEqual(flow["step_id"], "serial")
        # A nonexistent port produces a form error, never a fake configured entry.
        flow = await self.hass.config_entries.flow.async_configure(
            flow["flow_id"], {"device": "/dev/gryfsmart-does-not-exist"}
        )
        self.assertEqual(flow["errors"]["base"], "cannot_connect")
        self.hass.config_entries.flow.async_abort(flow["flow_id"])

    async def test_expert_panel_and_read_only_connection_check(self):
        import asyncio
        import inspect
        from types import SimpleNamespace
        from unittest.mock import patch

        from custom_components.gryfsmart import panel

        with patch.object(panel.panel_custom, "async_register_panel", wraps=panel.panel_custom.async_register_panel) as register:
            flow = await self.hass.config_entries.flow.async_init("gryfsmart", context={"source": "user"})
            flow = await self.hass.config_entries.flow.async_configure(flow["flow_id"], {"next_step_id": "ethernet"})
            flow = await self.hass.config_entries.flow.async_configure(
                flow["flow_id"], {"host": self.settings["host"], "port": self.settings["port"]}
            )
            await self.hass.async_block_till_done()
        entry = flow["result"]
        registrations = {call.kwargs["frontend_url_path"]: call.kwargs for call in register.call_args_list}
        self.assertEqual(set(registrations), {"gryfsmart-config", "gryfexpert"})
        self.assertIsNone(registrations["gryfsmart-config"]["sidebar_title"])
        self.assertEqual(registrations["gryfexpert"]["sidebar_title"], "GRYFEXPERT")
        self.assertTrue(all(call["require_admin"] for call in registrations.values()))

        results, errors = [], []
        connection = SimpleNamespace(
            user=SimpleNamespace(is_admin=True),
            send_result=lambda _, value: results.append(value),
            send_error=lambda _, code, text: errors.append((code, text)),
        )
        handler = inspect.unwrap(panel.config_command)
        request = {"id": 990, "action": "diagnostics", "entry": entry.entry_id}
        hub = entry.runtime_data
        before = list(self.emulator.commands)
        await handler(self.hass, connection, dict(request, action="modules"))
        self.assertEqual(self.emulator.commands, before, "Opening the panel must use cached state")
        await handler(self.hass, connection, dict(request, action="inputs"))
        self.assertEqual(results.pop()["events"], [])
        await handler(self.hass, connection, dict(request, action="errors"))
        self.assertIsInstance(results.pop()["errors"], list)
        self.assertEqual(self.emulator.commands, before, "Input cursor and history must be passive")
        self.assertTrue(results[-1][0]["connection"]["connected"])

        # A check cannot overtake the bridge gate, even though its requests are read-only.
        await hub.wire_gate.acquire()
        task = asyncio.create_task(handler(self.hass, connection, request))
        await asyncio.sleep(0.02)
        self.assertEqual(self.emulator.commands, before)
        self.assertFalse(task.done())
        hub.wire_gate.release()
        await task
        self.assertEqual(errors, [])
        self.assertGreater(results[-1]["diagnostics"]["checked_at"], 0)
        self.assertEqual(sum(m["online"] for m in results[-1]["modules"]), 5)
        checks = self.emulator.commands[len(before):]
        self.assertTrue(checks)
        self.assertTrue(all(command.startswith(("AT+Find=", "AT+Get", "AT+Read")) for command in checks), checks)

        for field in ("service_active", "recovery_pending"):
            setattr(hub.client, field, True)
            before = list(self.emulator.commands)
            await handler(self.hass, connection, request)
            self.assertEqual(errors[-1][0], "configuration_error")
            self.assertEqual(self.emulator.commands, before)
            setattr(hub.client, field, False)

        connection.user.is_admin = False
        before = list(self.emulator.commands)
        await handler(self.hass, connection, request)
        self.assertEqual(errors[-1][0], "unauthorized")
        self.assertEqual(self.emulator.commands, before)
        connection.user.is_admin = True

        # Missing identity alone must not hide fresh, validated readings.
        self.emulator.ignore = "AT+Find=2"
        await handler(self.hass, connection, request)
        row = next(m for m in results[-1]["modules"] if m["id"] == 2)
        self.assertTrue(row["online"])
        self.assertEqual(row["health"]["groups"]["identity"], "missing")
        self.assertEqual(row["health"]["groups"]["outputs"], "ok")
        self.assertIn("AT+Find=2", row["health"]["missing"])
        await hub.client.close()
        before = list(self.emulator.commands)
        await handler(self.hass, connection, request)
        self.assertIn("Brak połączenia", errors[-1][1])
        self.assertEqual(self.emulator.commands, before)

        self.assertTrue(await self.hass.config_entries.async_unload(entry.entry_id))
        self.assertNotIn("gryfexpert", self.hass.data["frontend_panels"])
        self.assertNotIn("gryfsmart-config", self.hass.data["frontend_panels"])
        self.assertNotIn(entry.entry_id, self.hass.data[panel.KEY]["diagnostics"])


if __name__ == "__main__":
    unittest.main()
