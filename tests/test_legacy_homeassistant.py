"""Import actual YAML identities into a real HA registry without touching hardware."""

import importlib.util
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from .support import Emulator


@unittest.skipUnless(
    importlib.util.find_spec("homeassistant"), "Home Assistant runtime is tested in Linux CI"
)
class LegacyHomeAssistantTests(unittest.IsolatedAsyncioTestCase):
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
        self.transport = await self.emulator.start()

    async def asyncTearDown(self):
        for entry in self.hass.config_entries.async_entries("gryfsmart"):
            await self.hass.config_entries.async_unload(entry.entry_id)
        await self.emulator.stop()
        await self.hass.async_stop()
        self.folder.cleanup()

    async def test_yaml_import_adopts_registry_and_retains_input_events(self):
        from homeassistant.data_entry_flow import FlowResultType
        from homeassistant.helpers import area_registry as ar
        from homeassistant.helpers import entity_registry as er

        from custom_components.gryfsmart import client, config_flow

        # Representative addresses span gateway, relays and shutter modules. The
        # standalone test separately validates the complete 47+1+8+80 deployment.
        yaml = {
            "port": "/dev/ttyS0",
            "module_count": 5,
            "light": [
                {"id": 11, "name": "Lampa WC parter"},
                {"id": 21, "name": "Kinkiet hol 2"},
                {"id": 31, "name": "  Łazienka dół  "},
            ],
            "output": [{"id": 12, "name": "Zbiornik ogrod"}],
            "cover": [{"id": 42, "name": "Roleta salon", "time": 300}],
            "input": [{"id": 11, "name": "Przycisk WC"}, {"id": 21, "name": "Przycisk hol"}],
            "binary_sensor": [{"id": 11, "name": "Drzwi WC", "device_class": "door"}],
        }
        registry = er.async_get(self.hass)
        area = ar.async_get(self.hass).async_create("Parter")
        original = {}
        for kind in ("light", "output", "cover", "input", "binary_sensor"):
            domain = {"output": "switch", "input": "sensor"}.get(kind, kind)
            for index, row in enumerate(yaml[kind]):
                entity = registry.async_get_or_create(
                    domain,
                    "gryfsmart",
                    row["name"],
                    config_entry=None,
                    suggested_object_id=f"istniejaca_{kind}_{index}",
                    original_name=row["name"],
                )
                entity = registry.async_update_entity(
                    entity.entity_id, area_id=area.id, name=f"Nazwa użytkownika {row['name']}"
                )
                self.assertIsNone(entity.config_entry_id)
                original[domain, row["name"]] = entity

        # Keep serial import settings intact; substitute only the underlying
        # stream with the wire emulator, including the production reader/parser.
        serial_connections = []
        connect = client.GryfClient.connect

        async def open_emulator(instance):
            settings = instance.settings
            serial_connections.append(dict(settings))
            instance.settings = settings | self.transport
            try:
                await connect(instance)
            finally:
                instance.settings = settings

        with (
            patch.object(client.GryfClient, "connect", new=open_emulator),
            patch.object(config_flow, "validate", new=AsyncMock()) as validate,
        ):
            flow = await self.hass.config_entries.flow.async_init(
                "gryfsmart", context={"source": "import"}, data=yaml
            )
            self.assertEqual(flow["type"], FlowResultType.CREATE_ENTRY, flow)
            await self.hass.async_block_till_done()
            entry = flow["result"]
            self.assertEqual(entry.state.value, "loaded")
            self.assertEqual(entry.data["connection"], "serial")
            self.assertEqual(entry.data["device"], "/dev/ttyS0")
            self.assertEqual(len(serial_connections), 1)
            self.assertEqual(serial_connections[0]["connection"], "serial")
            validate.assert_not_awaited()

            for (domain, unique_id), before in original.items():
                with self.subTest(domain=domain, unique_id=unique_id):
                    self.assertEqual(
                        registry.async_get_entity_id(domain, "gryfsmart", unique_id), before.entity_id
                    )
                    after = registry.async_get(before.entity_id)
                    self.assertEqual(after.config_entry_id, entry.entry_id)
                    self.assertEqual(after.area_id, area.id)
                    self.assertEqual(after.name, before.name)
                    self.assertEqual(after.original_name, unique_id)
                    self.assertIsNone(after.device_id)
                    self.assertIsNotNone(self.hass.states.get(before.entity_id))

            # Configured lights and numeric inputs must not produce modern
            # switch/binary duplicates with different registry identities.
            for domain, suffix in (
                ("switch", "ETH0606T_1_relay_1"),
                ("switch", "R0808_2_relay_1"),
                ("switch", "R0806T_3_relay_1"),
                ("binary_sensor", "ETH0606T_1_input_1"),
                ("binary_sensor", "R0808_2_input_1"),
            ):
                self.assertIsNone(registry.async_get_entity_id(
                    domain, "gryfsmart", f"{entry.unique_id}_{suffix}"
                ))

            self.assertTrue(self.emulator.commands)
            for command in self.emulator.commands:
                self.assertTrue(command.startswith((
                    "AT+Find=", "AT+Net=", "AT+Discovery=", "AT+Get", "AT+ReadTemp=", "AT+NameGet="
                )), f"YAML startup sent a hardware mutation: {command}")

            sensor = original["sensor", "Przycisk WC"].entity_id
            binary = original["binary_sensor", "Drzwi WC"].entity_id
            self.assertEqual(self.hass.states.get(sensor).attributes["device_class"], "enum")
            self.assertEqual(self.hass.states.get(binary).attributes["device_class"], "door")
            self.assertEqual(self.hass.states.get(sensor).attributes["options"], ["0", "1", "2", "3"])
            for frame, value, binary_value in (
                ("I=1,0,0,0,0,0,0", "0", "on"),
                ("I=1,1,0,0,0,0,0", "1", "off"),
                ("PS=1,1", "2", "off"),
                ("PL=1,1", "3", "off"),
                # Even an unchanged snapshot ends the transient button value.
                ("I=1,1,0,0,0,0,0", "1", "off"),
                ("I=1,0,0,0,0,0,0", "0", "on"),
            ):
                await self.emulator.broadcast(frame)
                await self.hass.async_block_till_done()
                self.assertEqual(self.hass.states.get(sensor).state, value, frame)
                self.assertEqual(self.hass.states.get(binary).state, binary_value, frame)

            # A second YAML import is idempotent and cannot claim the serial
            # port with another config entry or alter existing entity IDs.
            repeated = await self.hass.config_entries.flow.async_init(
                "gryfsmart", context={"source": "import"}, data=yaml
            )
            self.assertEqual(repeated["type"], FlowResultType.ABORT)
            self.assertEqual(repeated["reason"], "already_configured")
            await self.hass.async_block_till_done()
            self.assertEqual(len(self.hass.config_entries.async_entries("gryfsmart")), 1)
            self.assertEqual(len(serial_connections), 1)
            for (domain, unique_id), before in original.items():
                self.assertEqual(
                    registry.async_get_entity_id(domain, "gryfsmart", unique_id), before.entity_id
                )

            # Editing an unchanged serial endpoint must validate through its
            # current reader under the wire gate, including while a session
            # owns the wire. Only the subsequent, explicit reload may reopen it.
            alias = Path(self.folder.name) / "serial-by-id"
            await self.hass.async_add_executor_job(alias.symlink_to, "/dev/ttyS0")
            self.assertEqual(
                await config_flow.endpoint(self.hass, {"connection": "serial", "device": str(alias)}),
                await config_flow.endpoint(self.hass, {"connection": "serial", "device": "/dev/ttyS0"}),
            )
            hub = entry.runtime_data
            identity = hub.client.identity
            identity_connections = []

            async def identity_under_gate():
                self.assertTrue(hub.wire_gate.locked())
                identity_connections.append(len(serial_connections))
                result = await identity()
                self.assertTrue(hub.wire_gate.locked())
                return result

            with (
                patch.object(hub.client, "identity", new=identity_under_gate),
                patch.object(config_flow, "serial_ports", new=AsyncMock(return_value=[])),
            ):
                options = await self.hass.config_entries.options.async_init(entry.entry_id)
                self.assertEqual(options["type"], FlowResultType.MENU)
                options = await self.hass.config_entries.options.async_configure(
                    options["flow_id"], {"next_step_id": "serial"}
                )
                self.assertEqual(options["type"], FlowResultType.FORM)

                for flag in ("service_active", "recovery_pending"):
                    setattr(hub.client, flag, True)
                    try:
                        options = await self.hass.config_entries.options.async_configure(
                            options["flow_id"], {"device": "/dev/ttyS0"}
                        )
                        self.assertEqual(options["type"], FlowResultType.FORM, flag)
                        self.assertEqual(options["errors"], {"base": "cannot_connect"}, flag)
                        self.assertEqual(identity_connections, [], flag)
                        self.assertEqual(len(serial_connections), 1, flag)
                        validate.assert_not_awaited()
                    finally:
                        setattr(hub.client, flag, False)

                options = await self.hass.config_entries.options.async_configure(
                    options["flow_id"], {"device": "/dev/ttyS0"}
                )
                self.assertEqual(options["type"], FlowResultType.CREATE_ENTRY, options)
                self.assertEqual(identity_connections, [1])
                validate.assert_not_awaited()
                await self.hass.async_block_till_done()

            self.assertEqual(entry.state.value, "loaded")
            self.assertIsNot(entry.runtime_data, hub)
            self.assertFalse(hub.client.connected)
            self.assertEqual(len(serial_connections), 2)
            self.assertTrue(entry.runtime_data.client.connected)
            self.assertNotIn("legacy", entry.options)
            for (domain, unique_id), before in original.items():
                self.assertEqual(
                    registry.async_get_entity_id(domain, "gryfsmart", unique_id), before.entity_id
                )
                after = registry.async_get(before.entity_id)
                self.assertEqual(after.area_id, area.id)
                self.assertEqual(after.name, before.name)
