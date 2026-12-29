"""Shared device identity and push updates."""

from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity import DeviceInfo, Entity

from .const import DOMAIN
from .legacy import legacy_entity_config
from .names import label
from .polling import accessible
from .protocol import ProtocolError


class GryfEntity(Entity):
    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, hub, module, key, name):
        self.hub, self.module = hub, module
        namespace = hub.entry.unique_id or hub.entry.entry_id
        identifier = f"{namespace}_{module.registry_model}_{module.id}"
        self._attr_unique_id = f"{identifier}_{key}"
        self._name_key, self._fallback_name = key, name
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, identifier)},
            name=label(module, "module", f"{module.display_model} ID {module.id}"),
            manufacturer="GRYFSMART",
            model=module.display_model,
            sw_version=module.firmware,
        )
        gateway = hub.client.modules.get(1)
        if module.id != 1 and gateway and gateway.gateway:
            self._attr_device_info["via_device"] = (DOMAIN, f"{namespace}_{gateway.registry_model}_1")
        kind, _, channel = key.partition("_")
        self._legacy_config = None
        if kind in ("relay", "cover", "input") and channel.isdecimal():
            self._legacy_config = legacy_entity_config(
                hub, module, "binary_sensor" if kind == "input" else kind, int(channel)
            )
        if self._legacy_config:
            self._attr_unique_id = self._legacy_config["unique_id"]
            self._attr_has_entity_name = False
            self._attr_device_info = None
            if "device_class" in self._legacy_config:
                self._attr_device_class = self._legacy_config["device_class"]

    @property
    def name(self):
        if self._legacy_config:
            return self._legacy_config["name"]
        return label(self.module, self._name_key, self._fallback_name)

    @property
    def extra_state_attributes(self):
        if self._legacy_config:
            return {"id": self.module.id, "pin": self._legacy_config["channel"]}
        return None

    @property
    def module_state(self):
        return self.hub.client.store.states[self.module.id]

    @property
    def available(self):
        state = self.module_state
        if not self.hub.client.connected or not state.online or state.mismatch:
            return False
        # OLD boards without GetInputs/GetOut use push reports only. Retain
        # the previous unknown state until their first spontaneous report.
        if self.module.old and (self._name_key.startswith(("input_", "event_")) or
                                (self._name_key.startswith("relay_") and int(self.module.firmware) < 11)):
            return True
        return accessible(state, self._name_key)

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        self.async_on_remove(self.hub.subscribe(self.async_write_ha_state))

    async def operation(self, awaitable):
        try:
            await awaitable
        except (OSError, TimeoutError, ProtocolError) as error:
            raise HomeAssistantError(str(error)) from error
