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
from .gateways import (
    COMMON_MAC,
    Gateway,
    bound_mac,
    find_owner,
    fresh_device,
    mac_id,
    manager,
    options,
    route,
)
from .legacy import legacy_settings
from .protocol import IncompatibleFirmware, ProtocolError


async def validate(settings, hass=None):
    client = GryfClient(settings)
    try:
        await client.connect()
        module = await client.identity()
        if hass is not None:
            await manager(hass).verify(client, module)
        return module, client.gateway_mac
    finally:
        await client.close()


async def endpoint(hass, settings):
    if settings.get("connection") == "ethernet":
        return ("ethernet", *route(settings))
    path = settings.get("device", "")
    path = await hass.async_add_executor_job(os.path.realpath, path) if path else ""
    return ("serial", path)


def schema(connection, defaults=None, ports=None):
    defaults = defaults or {}
    branch = vol.Optional("branch_name", default=defaults.get("branch_name", ""))
    if connection == "ethernet":
        return vol.Schema(
            {
                branch: vol.All(str, vol.Length(max=60)),
                vol.Required("host", default=defaults.get("host", "192.168.1.200")): str,
                vol.Required("port", default=defaults.get("port", DEFAULT_PORT)): vol.All(
                    vol.Coerce(int), vol.Range(min=1, max=65535)
                ),
            }
        )
    return vol.Schema(
        {
            branch: vol.All(str, vol.Length(max=60)),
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


def change_allowed(entry):
    hub = getattr(entry, "runtime_data", None)
    if not hub:
        return True
    return (not hub.client.connected and not hub.client.service_active
            and not hub.client.recovery_pending)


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
        self._seen = await manager(self.hass).scan()
        return self.async_show_menu(step_id="user", menu_options=["detected", "ethernet", "serial"])

    async def async_step_detected(self, user_input=None):
        if user_input is None:
            self._seen = await manager(self.hass).scan(fresh=True)
        choices = {}
        for device in self._seen:
            try:
                owner = find_owner(self._async_current_entries(), device)
            except ProtocolError:
                continue
            if owner and route(options(owner)) == (device.ip, device.port):
                continue
            choices[device.mac] = (
                f"{device.model} · {device.ip}:{device.port} · {device.mac}"
                + (f" · {owner.title}" if owner else "")
            )
        if user_input is not None and user_input["gateway"] in choices:
            item = next(d for d in self._seen if d.mac == user_input["gateway"])
            return await self.async_step_discovery(item)
        if not choices:
            return self.async_abort(reason="no_gateways")
        return self.async_show_form(
            step_id="detected", data_schema=vol.Schema({vol.Required("gateway"): vol.In(choices)}),
            description_placeholders={"skipped": str(len(self._seen) - len(choices))},
        )

    async def async_step_discovery(self, discovery_info):
        device = self._device = discovery_info
        if not isinstance(device, Gateway) or not device.usable:
            return self.async_abort(reason="invalid_gateway")
        try:
            self._owner = find_owner(self._async_current_entries(), device)
        except ProtocolError:
            return self.async_abort(reason="already_configured")
        if self._owner and route(options(self._owner)) == (device.ip, device.port):
            return self.async_abort(reason="already_configured")
        self._previous = options(self._owner) if self._owner else None
        # A proposed address change must not create another registry namespace.
        await self.async_set_unique_id(mac_id(device.mac))
        self.context["title_placeholders"] = {"name": f"{device.model} · {device.ip}"}
        return await self.async_step_confirm_gateway()

    async def async_step_confirm_gateway(self, user_input=None):
        item, owner = self._device, self._owner
        title = owner.title if owner else f"GRYFSMART {item.ip}"
        errors = {}
        if user_input is not None:
            try:
                current = fresh_device(await manager(self.hass).scan(fresh=True), item)
                if find_owner(self._async_current_entries(), current) is not owner:
                    return self.async_abort(reason="already_configured")
                if owner and (options(owner) != self._previous or not change_allowed(owner)):
                    return self.async_abort(reason="busy")
                settings = dict(connection="ethernet", host=item.ip, port=item.port,
                                gateway_model=item.model, gateway_mac=item.mac)
                await validate(settings, self.hass)
                if find_owner(self._async_current_entries(), current) is not owner:
                    return self.async_abort(reason="already_configured")
                name = user_input.get("branch_name", "").strip() or title
                if owner:
                    if options(owner) != self._previous or not change_allowed(owner):
                        return self.async_abort(reason="busy")
                    self.hass.config_entries.async_update_entry(
                        owner, title=name, data=dict(owner.data) | settings,
                        options=dict(owner.options) | settings,
                    )
                    if owner.state != config_entries.ConfigEntryState.LOADED:
                        self.hass.async_create_task(self.hass.config_entries.async_reload(owner.entry_id))
                    return self.async_abort(reason="ip_updated")
                self._abort_if_unique_id_configured()
                return self.async_create_entry(title=name, data=settings)
            except IncompatibleFirmware:
                errors["base"] = "firmware_required"
            except (OSError, TimeoutError, ProtocolError):
                errors["base"] = "confirm_failed"
        return self.async_show_form(
            step_id="confirm_gateway",
            data_schema=vol.Schema({
                vol.Optional("branch_name", default=title): vol.All(str, vol.Length(max=60))
            }),
            description_placeholders={
                "model": item.model, "mac": item.mac,
                "destination": f"{item.ip}:{item.port}",
                "previous": (str(options(owner).get("host", "")) if owner else "—"),
            }, errors=errors,
        )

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
                name = settings.pop("branch_name", "").strip()
                module, mac = await validate(settings, self.hass)
                if module.gateway:
                    settings["gateway_model"] = module.model
                if mac and mac != COMMON_MAC and any(
                    bound_mac(e) == mac for e in self._async_current_entries()
                ):
                    return self.async_abort(reason="already_configured")
                if mac and mac != COMMON_MAC:
                    await self.async_set_unique_id(mac_id(mac))
                    self._abort_if_unique_id_configured()
                    settings["gateway_mac"] = mac
                else:
                    await self.async_set_unique_id(uuid.uuid4().hex)
                label = settings.get("host") or settings.get("device")
                return self.async_create_entry(title=name or f"GRYFSMART {label}", data=settings)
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
        return await validate(settings, self.hass)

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
                name = settings.pop("branch_name", "").strip()
                module, mac = await self._validate_connection(settings, defaults)
                previous = (defaults.get("gateway_mac") or "").lower()
                if ((previous and previous != mac and connection == "ethernet")
                        or (mac and mac != COMMON_MAC and any(
                            e.entry_id != self.config_entry.entry_id and bound_mac(e) == mac
                            for e in self.hass.config_entries.async_entries(DOMAIN)
                        ))):
                    errors["base"] = "wrong_gateway"
                else:
                    settings["gateway_mac"] = mac if mac != COMMON_MAC else None
                    settings["gateway_model"] = module.model if module.gateway else None
                    if name and self.config_entry.title != name:
                        self.hass.config_entries.async_update_entry(self.config_entry, title=name)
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
            data_schema=schema(connection, user_input or (defaults | {"branch_name": self.config_entry.title[:60]}), ports),
            errors=errors,
        )
