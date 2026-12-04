"""Original numeric input entities backed by shared modern contact events."""

from typing import ClassVar

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity

from .entity import GryfEntity
from .legacy import legacy_entity_config


class GryfLegacyInputSensor(GryfEntity, SensorEntity):
    _attr_has_entity_name = False
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options: ClassVar = ["0", "1", "2", "3"]
    EVENT_VALUES: ClassVar = {"opened": "0", "closed": "1", "short_press": "2", "long_press": "3"}
    ICONS: ClassVar = {"0": "mdi:light-switch-off", "1": "mdi:light-switch",
                      "2": "mdi:gesture-tap", "3": "mdi:gesture-tap-hold"}

    def __init__(self, hub, module, channel, config=None):
        config = config or legacy_entity_config(hub, module, "input", channel)
        if config is None:
            raise ValueError("Brak konfiguracji starszej encji input")
        super().__init__(hub, module, f"input_{channel}", config["name"])
        self.channel = channel
        self.legacy_config = config
        self._legacy_config = config
        self._attr_unique_id = config["unique_id"]
        self._attr_device_info = None
        # A binary sensor may intentionally share this physical input. Its
        # class is domain-specific and must not replace the numeric enum class.
        self._attr_device_class = SensorDeviceClass.ENUM
        self._event_value = self._event_inputs = None

    @property
    def name(self):
        return self.legacy_config["name"]

    @property
    def extra_state_attributes(self):
        return {"id": self.module.id, "pin": self.channel}

    @property
    def native_value(self):
        inputs = self.module_state.inputs
        if self._event_value is not None and inputs is self._event_inputs:
            return self._event_value
        return str(inputs[self.channel - 1]) if inputs is not None else None

    @property
    def icon(self):
        return self.ICONS.get(self.native_value, "mdi:light-switch-off")

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        self.async_on_remove(self.hub.subscribe_event(self.module.id, self.channel, self._event))

    def _event(self, event):
        if event not in self.EVENT_VALUES:
            return
        self._event_value = self.EVENT_VALUES[event]
        self._event_inputs = self.module_state.inputs
        self.async_write_ha_state()
