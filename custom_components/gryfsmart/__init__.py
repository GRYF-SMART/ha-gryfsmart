"""GRYFSMART local Ethernet and RS-232 integration."""

import asyncio
import logging
import time
from contextlib import suppress

import voluptuous as vol
from homeassistant.const import EVENT_HOMEASSISTANT_STOP
from homeassistant.core import SupportsResponse
from homeassistant.exceptions import ConfigEntryNotReady, HomeAssistantError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import service
from homeassistant.helpers.storage import Store

from . import audit
from .bridge import ExpertBridge
from .client import GryfClient, ServiceBusy
from .commands import CATALOG
from .const import DOMAIN, PLATFORMS
from .firmware import FirmwareManager
from .gateways import COMMON_MAC, bound_mac, manager, options, route
from .legacy import validate_legacy, validate_legacy_modules
from .monitoring import MONITOR, Monitoring
from .panel import register, unregister
from .project_names import apply_labels
from .protocol import ProtocolError
from .reporting import report_once
from .system import sync_names

_LOGGER = logging.getLogger(__name__)
def _legacy_schema(value):
    try:
        return validate_legacy(value)
    except ValueError as error:
        raise vol.Invalid(str(error)) from error


CONFIG_SCHEMA = vol.Schema({vol.Optional(DOMAIN): _legacy_schema}, extra=vol.ALLOW_EXTRA)


async def async_setup(hass, config):
    legacy = config.get("gryf360_pilot")
    pilot = legacy.get("entry_id", "auto") if isinstance(legacy, dict) else None
    store = Store(hass, 1, MONITOR, private=True, atomic_writes=True)
    hass.data[MONITOR] = Monitoring(hass, store, report_once, pilot)
    await hass.data[MONITOR].load()
    if DOMAIN in config:
        hass.async_create_task(hass.config_entries.flow.async_init(
            DOMAIN, context={"source": "import"}, data=config[DOMAIN]
        ))

    async def inspect_installation(call):
        entries = [e for e in hass.config_entries.async_entries(DOMAIN)
                   if getattr(e, "runtime_data", None) and
                   ("entry_id" not in call.data or e.entry_id == call.data["entry_id"])]
        if len(entries) != 1:
            raise HomeAssistantError("Wybierz jedną aktywną instalację GRYFSMART")
        try:
            return audit.operation(entries[0].runtime_data, call.data["mode"], call.data.get("module_id"))
        except ProtocolError as error:
            raise HomeAssistantError(str(error)) from error

    service.async_register_admin_service(
        hass, DOMAIN, "inspect_installation", inspect_installation,
        schema=vol.Schema({
            vol.Optional("entry_id"): cv.string,
            vol.Optional("module_id"): vol.All(vol.Coerce(int), vol.Range(min=1, max=35)),
            vol.Optional("mode", default="summary"): vol.In(
                ["start", "stop", "report", "scan", "summary", "details", "fingerprints"]),
        }), supports_response=SupportsResponse.ONLY,
    )

    async def protocol_command(call):
        entry = hass.config_entries.async_get_entry(call.data["entry_id"])
        if entry is None or entry.domain != DOMAIN or not getattr(entry, "runtime_data", None):
            raise HomeAssistantError("Integracja GRYFSMART nie jest uruchomiona")
        try:
            result = await entry.runtime_data.client.protocol_command(
                call.data["module_id"], call.data["command"], call.data["parameters"]
            )
        except (ProtocolError, OSError, TimeoutError) as error:
            raise HomeAssistantError(str(error)) from error
        return result if call.return_response else None

    service.async_register_admin_service(
        hass, DOMAIN, "protocol_command", protocol_command,
        schema=vol.Schema({
            vol.Required("entry_id"): cv.string,
            vol.Required("module_id"): vol.All(vol.Coerce(int), vol.Range(min=1, max=35)),
            vol.Required("command"): vol.In(CATALOG["commands"]),
            vol.Optional("parameters", default=list): list,
        }), supports_response=SupportsResponse.OPTIONAL,
    )
    if hasattr(service, "async_register_platform_entity_service"):
        service.async_register_platform_entity_service(
            hass, DOMAIN, "pulse", entity_domain="switch",
            schema={vol.Required("duration"): vol.All(vol.Coerce(float), vol.Range(min=0.1, max=60))},
            func="async_pulse",
        )
        service.async_register_platform_entity_service(
            hass, DOMAIN, "shutter_action", entity_domain="cover",
            schema={
                vol.Required("action"): vol.All(vol.Coerce(int), vol.In([1, 2, 3, 4, 5, 7, 8, 9, 10])),
                vol.Optional("value", default=0): vol.All(vol.Coerce(int), vol.Range(min=0, max=255)),
            },
            func="async_shutter_action",
        )
    return True


class GryfHub:
    def __init__(self, hass, entry):
        self.hass, self.entry = hass, entry
        self.listeners, self.event_listeners = set(), {}
        self.entry_settings = options(entry)
        self.client = GryfClient(dict(self.entry_settings), self.changed, self.event)
        self.client.verify_gateway = manager(hass).verify
        self.task = None
        self.audit_task = None
        self.errors = Store(hass, 1, f"gryfsmart_errors_{entry.entry_id}")
        self.errors_pending = False
        self.rule_store = Store(hass, 1, f"gryfsmart_rule_backup_{entry.entry_id}")
        self.client.backup_rule = self.backup_rule
        self.wire_gate = asyncio.Lock()
        self.bridge = ExpertBridge(self, Store(hass, 1, f"gryfsmart_flash_{entry.entry_id}"))
        self.firmware = FirmwareManager(self)
        self.names_lock = asyncio.Lock()
        self.name_store = Store(hass, 1, f"gryfsmart_names_{entry.entry_id}")
        self.saved_names = {}

    async def backup_rule(self, module, number, baseline):
        previous = await self.rule_store.async_load() or {}
        previous[f"{module.model}:{module.id}:{number}"] = {"at": time.time(), "rule": baseline}
        await self.rule_store.async_save(previous)

    def changed(self):
        for listener in tuple(self.listeners):
            listener()

    def event(self, address, channel, event):
        for listener in tuple(self.event_listeners.get((address, channel), ())):
            listener(event)

    def subscribe(self, listener):
        self.listeners.add(listener)
        return lambda: self.listeners.discard(listener)

    def subscribe_event(self, address, channel, listener):
        listeners = self.event_listeners.setdefault((address, channel), set())
        listeners.add(listener)
        return lambda: listeners.discard(listener)

    def error_snapshot(self):
        self.errors_pending = False
        return [row.copy() for row in self.client.monitor.failures]

    def schedule_errors(self):
        if not self.errors_pending:
            self.errors_pending = True
            self.errors.async_delay_save(self.error_snapshot, 30)

    async def start(self):
        self.client.monitor.failures.extend(await self.errors.async_load() or [])
        self.client.monitor.on_failure = self.schedule_errors
        self.saved_names = await self.name_store.async_load() or {}
        await self.bridge.flash.load()
        if self.bridge.flash.pending:
            apply_labels(self.client.modules, self.saved_names)
            await self.bridge.start()
            return
        await self.client.connect()
        await self.client.discover()
        self.validate_legacy_channels()
        await self.refresh_names()
        await self.client.refresh()
        await self.bridge.start()

    def validate_legacy_channels(self):
        """Never silently drop configured channels during a YAML migration."""
        try:
            validate_legacy_modules(self.client.settings, self.client.modules)
        except ValueError as error:
            raise ProtocolError(str(error)) from error

    async def refresh_names(self):
        async with self.names_lock:
            errors = await self.client.read_names()
            apply_labels(self.client.modules, self.saved_names)
            sync_names(self.hass, self.entry, self)
            self.changed()
            return errors

    async def save_names(self, updates):
        async with self.names_lock:
            merged = self.merged_names(updates)
            await self.name_store.async_save(merged)
            self.show_names(merged)

    def merged_names(self, updates):
        merged = {key: {"model": value["model"], "names": dict(value["names"]), "groups": dict(value.get("groups", {}))}
                  for key, value in self.saved_names.items()}
        for address, record in updates.items():
            old = merged.get(address, {})
            module = self.client.modules.get(int(address))
            same = old.get("model") == record["model"] or (
                module is not None and module.labels_match(old.get("model"))
                and module.labels_match(record["model"])
            )
            names = dict(old.get("names", {})) if same else {}
            names.update(record["names"])
            groups = record.get("groups", old.get("groups", {}) if same else {})
            merged[address] = {"model": record["model"], "names": names, "groups": groups}
        return merged

    def show_names(self, merged):
        self.saved_names = merged
        apply_labels(self.client.modules, merged)
        sync_names(self.hass, self.entry, self)
        self.changed()

    async def run(self):
        """Poll independently of push traffic; refresh moving covers every second."""
        next_poll, reconnect_delay = time.monotonic() + 30, 2
        try:
            while True:
                await asyncio.sleep(1)
                async with self.wire_gate:
                    if self.client.recovery_pending:
                        continue
                    try:
                        if not self.client.connected:
                            await self.client.connect()
                            direct = await self.client.identity()
                            expected = self.client.modules.get(direct.id)
                            if expected is None or expected.model != direct.model:
                                raise ProtocolError("Connected network changed; rescan modules")
                            saved_mac = self.client.settings.get("gateway_mac")
                            if saved_mac and self.client.gateway_mac != saved_mac.lower():
                                raise ProtocolError("Gateway MAC changed")
                            await self.refresh_names()
                            await self.client.refresh()
                            next_poll, reconnect_delay = time.monotonic() + 30, 2
                        if time.monotonic() >= next_poll:
                            await self.client.refresh()
                            next_poll = time.monotonic() + 30
                        details = set(self.client.details)
                        for address, state in self.client.store.states.items():
                            details.update(
                                (address, channel)
                                for channel, status in state.shutters.items()
                                if status[0] or status[4]
                            )
                        for address, channel in details:
                            try:
                                await self.client.read_shutter(address, channel)
                            except (TimeoutError, ProtocolError):
                                self.client.details.discard((address, channel))
                        # Also expire temperature availability without incoming frames.
                        self.changed()
                    except ServiceBusy:
                        continue
                    except (OSError, TimeoutError, ProtocolError) as error:
                        _LOGGER.debug("GRYFSMART reconnect: %s", error)
                        await self.client.close()
                        self.changed()
                        await asyncio.sleep(reconnect_delay)
                        reconnect_delay = min(reconnect_delay * 2, 30)
        except asyncio.CancelledError:
            pass

    async def stop(self):
        await self.hass.data[MONITOR].detach(self)
        if self.audit_task:
            self.audit_task.cancel()
            await asyncio.gather(self.audit_task, return_exceptions=True)
        await self.firmware.stop()
        await self.bridge.stop()
        if self.task:
            self.task.cancel()
            with suppress(asyncio.CancelledError):
                await self.task
        await self.client.close()
        if self.errors_pending:
            await self.errors.async_save(self.error_snapshot())


async def async_remove_entry(hass, entry):
    if MONITOR in hass.data:
        await hass.data[MONITOR].remove(entry.entry_id)
    await Store(hass, 1, f"gryfsmart_errors_{entry.entry_id}").async_remove()


async def async_setup_entry(hass, entry):
    manager(hass).start()
    hub = GryfHub(hass, entry)
    try:
        await hub.start()
        root = hub.client.modules.get(1)
        mac = hub.client.gateway_mac
        if root and root.gateway and route(hub.entry_settings) and mac and mac != COMMON_MAC:
            if any(other is not entry and bound_mac(other) == mac
                   for other in hass.config_entries.async_entries(DOMAIN)):
                raise ProtocolError("Bramka należy do innej gałęzi.")
            if not hub.entry_settings.get("gateway_mac") or not hub.entry_settings.get("gateway_model"):
                # Legacy UUIDs form part of every entity ID. Keep that namespace intact.
                binding = {"gateway_mac": mac, "gateway_model": root.model}
                hass.config_entries.async_update_entry(
                    entry, data=dict(entry.data) | binding,
                    options=(dict(entry.options) | binding) if entry.options else {},
                )
                hub.entry_settings.update(binding)
                hub.client.settings.update(binding)
    except (OSError, TimeoutError, ProtocolError) as error:
        await hub.stop()
        raise ConfigEntryNotReady(str(error)) from error
    entry.runtime_data = hub
    try:
        if root and root.gateway:
            dr.async_get(hass).async_get_or_create(
                config_entry_id=entry.entry_id,
                identifiers={(DOMAIN, f"{entry.unique_id or entry.entry_id}_{root.registry_model}_1")},
                name=root.names.get("module") or f"{root.display_model} ID 1",
                manufacturer="GRYFSMART", model=root.display_model, sw_version=root.firmware,
            )
        await register(hass, entry, hub)
        await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    except Exception:
        unregister(hass, entry)
        await hub.stop()
        raise
    entry.async_on_unload(entry.add_update_listener(_reload))

    async def stop_bridge(event):
        await hub.stop()

    entry.async_on_unload(hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, stop_bridge))
    # A background task does not hold HA startup open for this permanent loop.
    hub.task = entry.async_create_background_task(hass, hub.run(), "gryfsmart-monitor")
    hass.data[MONITOR].attach(hub)
    return True


async def _reload(hass, entry):
    if options(entry) != entry.runtime_data.entry_settings:
        await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass, entry):
    if await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        unregister(hass, entry)
        await entry.runtime_data.stop()
        return True
    return False
