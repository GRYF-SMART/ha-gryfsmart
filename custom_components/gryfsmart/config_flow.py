"""Configure the connection from the Home Assistant UI."""

import asyncio
import os
import re
import uuid

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.core import callback
from homeassistant.helpers import selector

from .client import GryfClient
from .const import DEFAULT_PORT, DOMAIN
from .legacy import legacy_settings
from .protocol import IncompatibleFirmware, ProtocolError


async def validate(settings):
    client = GryfClient(settings)
    try:
        await client.connect()
        module = await client.identity()
        return module, client.gateway_mac
    finally:
        await client.close()


async def endpoint(hass, settings):
    if settings.get("connection") == "ethernet":
        return ("ethernet", settings.get("host"), settings.get("port", DEFAULT_PORT))
    path = settings.get("device", "")
    path = await hass.async_add_executor_job(os.path.realpath, path) if path else ""
    return ("serial", path)


def schema(connection, defaults=None, ports=None):
    defaults = defaults or {}
    if connection == "ethernet":
        return vol.Schema(
            {
                vol.Required("host", default=defaults.get("host", "192.168.1.200")): str,
                vol.Required("port", default=defaults.get("port", DEFAULT_PORT)): vol.All(
                    vol.Coerce(int), vol.Range(min=1, max=65535)
                ),
            }
        )
    return vol.Schema(
        {
            vol.Required("device", default=defaults.get("device", "")): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=ports or [],
                    custom_value=True,
                    mode=selector.SelectSelectorMode.DROPDOWN,
                )
            )
        }
    )


async def serial_ports(hass):
    def enumerate_ports():
        from serial.tools.list_ports import comports

        return [
            {"value": item.device, "label": f"{item.device} — {item.description}"}
            for item in comports()
        ]

    return await hass.async_add_executor_job(enumerate_ports)


class GryfConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_import(self, user_input):
        """Import old YAML without opening a second serial connection."""
        try:
            settings = legacy_settings(user_input)
        except ValueError:
            return self.async_abort(reason="invalid_legacy")
        await self.async_set_unique_id(
            "legacy_" + uuid.uuid5(uuid.NAMESPACE_URL, "gryfsmart:" + settings["device"]).hex
        )
        self._abort_if_unique_id_configured(updates=settings)
        target = await endpoint(self.hass, settings)
        for entry in self._async_current_entries():
            existing = dict(entry.data) | dict(entry.options)
            if await endpoint(self.hass, existing) == target:
                return self.async_abort(reason="already_configured")
        return self.async_create_entry(
            title=f"GRYFSMART {settings['device']}", data=settings
        )

    async def async_step_user(self, user_input=None):
        return self.async_show_menu(step_id="user", menu_options=["ethernet", "serial"])

    async def async_step_ethernet(self, user_input=None):
        return await self._connection("ethernet", user_input)

    async def async_step_serial(self, user_input=None):
        return await self._connection("serial", user_input)

    async def _connection(self, connection, user_input):
        errors = {}
        if user_input is not None:
            settings = dict(user_input, connection=connection)
            try:
                target = await endpoint(self.hass, settings)
                for entry in self._async_current_entries():
                    existing = dict(entry.data) | dict(entry.options)
                    if await endpoint(self.hass, existing) == target:
                        return self.async_abort(reason="already_configured")
                _, mac = await validate(settings)
                if mac:
                    await self.async_set_unique_id("mac_" + mac.replace(":", ""))
                    self._abort_if_unique_id_configured()
                    settings["gateway_mac"] = mac
                else:
                    await self.async_set_unique_id(uuid.uuid4().hex)
                label = settings.get("host") or settings.get("device")
                return self.async_create_entry(title=f"GRYFSMART {label}", data=settings)
            except IncompatibleFirmware:
                errors["base"] = "firmware_required"
            except (OSError, TimeoutError, ProtocolError):
                errors["base"] = "cannot_connect"
        ports = await serial_ports(self.hass) if connection == "serial" else None
        return self.async_show_form(
            step_id=connection, data_schema=schema(connection, user_input, ports), errors=errors
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry):
        return GryfOptionsFlow()


class GryfOptionsFlow(config_entries.OptionsFlow):
    async def _validate_connection(self, settings, defaults):
        target = await endpoint(self.hass, settings)
        for entry in self.hass.config_entries.async_entries(DOMAIN):
            if entry.entry_id != self.config_entry.entry_id and await endpoint(self.hass, dict(entry.data) | dict(entry.options)) == target:
                raise ProtocolError("Połączenie jest już używane przez inną integrację GRYFSMART")
        hub = getattr(self.config_entry, "runtime_data", None)
        if await endpoint(self.hass, defaults) == target and hub:
            # Validating an unchanged port must never open a second reader.
            if hub.client.service_active or hub.client.recovery_pending:
                raise ProtocolError("Połączenie jest zajęte przez sesję serwisową")
            async with asyncio.timeout(5), hub.wire_gate:
                if hub.client.service_active or hub.client.recovery_pending or not hub.client.connected:
                    raise ProtocolError("Połączenie jest zajęte lub niedostępne")
                return await hub.client.identity(), hub.client.gateway_mac
        return await validate(settings)

    async def async_step_init(self, user_input=None):
        return self.async_show_menu(step_id="init", menu_options=["ethernet", "serial", "expert"])

    async def async_step_expert(self, user_input=None):
        defaults = dict(self.config_entry.data) | dict(self.config_entry.options)
        errors = {}
        if user_input is not None:
            if (not re.fullmatch(r"[0-9a-fA-F]{32}", user_input["expert_key"])
                    or not re.fullmatch(r"[A-Za-z0-9_-]{1,32}", user_input["expert_id"])):
                errors["base"] = "invalid_expert"
            else:
                return self.async_create_entry(
                    title="", data={k: v for k, v in (defaults | user_input).items() if k != "legacy"}
                )
            defaults.update(user_input)
        return self.async_show_form(step_id="expert", errors=errors, data_schema=vol.Schema({
            vol.Required("expert_enabled", default=defaults.get("expert_enabled", False)): bool,
            vol.Required("expert_port", default=defaults.get("expert_port", 4212)): vol.All(
                vol.Coerce(int), vol.Range(min=1024, max=65535)),
            vol.Required("expert_id", default=defaults.get("expert_id", "HA-1")): str,
            vol.Required("expert_key", default=defaults.get("expert_key", uuid.uuid4().hex)): str,
        }))

    async def async_step_ethernet(self, user_input=None):
        return await self._connection("ethernet", user_input)

    async def async_step_serial(self, user_input=None):
        return await self._connection("serial", user_input)

    async def _connection(self, connection, user_input):
        errors = {}
        defaults = dict(self.config_entry.data) | dict(self.config_entry.options)
        if user_input is not None:
            settings = dict(user_input, connection=connection)
            try:
                _, mac = await self._validate_connection(settings, defaults)
                previous = defaults.get("gateway_mac")
                if previous and mac and previous != mac:
                    errors["base"] = "wrong_gateway"
                else:
                    settings["gateway_mac"] = mac
                    return self.async_create_entry(
                        title="", data={k: v for k, v in (defaults | settings).items() if k != "legacy"}
                    )
            except IncompatibleFirmware:
                errors["base"] = "firmware_required"
            except (OSError, TimeoutError, ProtocolError):
                errors["base"] = "cannot_connect"
        ports = await serial_ports(self.hass) if connection == "serial" else None
        return self.async_show_form(
            step_id=connection,
            data_schema=schema(connection, user_input or defaults, ports),
            errors=errors,
        )
