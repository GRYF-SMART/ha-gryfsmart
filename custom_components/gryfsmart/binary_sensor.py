"""Contact inputs: on means electrically closed."""

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity

from .entity import GryfEntity
from .legacy import legacy_entity_config


async def async_setup_entry(hass, entry, async_add_entities):
    hub = entry.runtime_data
    async_add_entities(
        GryfInput(hub, module, channel)
        for module in hub.client.modules.values()
        for channel in range(1, module.inputs + 1)
        if not legacy_entity_config(hub, module, "input", channel)
        or legacy_entity_config(hub, module, "binary_sensor", channel)
    )


class GryfInput(GryfEntity, BinarySensorEntity):
    _attr_icon = "mdi:electric-switch"

    def __init__(self, hub, module, channel):
        super().__init__(hub, module, f"input_{channel}", f"Wejście {channel}")
        self.channel = channel
        if self._legacy_config:
            self._attr_device_class = self._legacy_config.get("device_class", BinarySensorDeviceClass.OPENING)

    @property
    def is_on(self):
        inputs = self.module_state.inputs
        if inputs is None:
            return None
        value = bool(inputs[self.channel - 1])
        return not value if self._legacy_config else value
