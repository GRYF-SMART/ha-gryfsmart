"""Relay lights preserving the original YAML light entity identifiers."""

from typing import ClassVar

from homeassistant.components.light import ColorMode, LightEntity

from .entity import GryfEntity
from .legacy import legacy_entity_config


async def async_setup_entry(hass, entry, async_add_entities):
    hub = entry.runtime_data
    lights = []
    for module in hub.client.modules.values():
        for channel in range(1, module.outputs + 1):
            if config := legacy_entity_config(hub, module, "light", channel):
                lights.append(GryfLegacyLight(hub, module, channel, config))
    async_add_entities(lights)


class GryfLegacyLight(GryfEntity, LightEntity):
    _attr_has_entity_name = False
    _attr_color_mode = ColorMode.ONOFF
    _attr_supported_color_modes: ClassVar = {ColorMode.ONOFF}

    def __init__(self, hub, module, channel, config=None):
        config = config or legacy_entity_config(hub, module, "light", channel)
        if config is None:
            raise ValueError("Brak konfiguracji starszej encji light")
        super().__init__(hub, module, f"relay_{channel}", config["name"])
        self.channel = channel
        self.legacy_config = config
        self._legacy_config = config
        self._attr_unique_id = config["unique_id"]
        self._attr_device_info = None
        self._attr_device_class = None

    @property
    def name(self):
        return self.legacy_config["name"]

    @property
    def extra_state_attributes(self):
        return {"id": self.module.id, "pin": self.channel}

    @property
    def is_on(self):
        outputs = self.module_state.outputs
        return bool(outputs[self.channel - 1]) if outputs is not None else None

    async def async_turn_on(self, **kwargs):
        await self.operation(self.hub.client.relay(self.module.id, self.channel, True))

    async def async_turn_off(self, **kwargs):
        await self.operation(self.hub.client.relay(self.module.id, self.channel, False))
