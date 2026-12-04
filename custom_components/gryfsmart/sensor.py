"""Temperature channels and firmware diagnostics."""

import time

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.const import EntityCategory, UnitOfTemperature

from .entity import GryfEntity
from .legacy import legacy_entity_config
from .legacy_sensor import GryfLegacyInputSensor


async def async_setup_entry(hass, entry, async_add_entities):
    hub = entry.runtime_data
    entities = [GryfExpertSession(hub)]
    for module in hub.client.modules.values():
        entities.append(GryfFirmware(hub, module))
        entities.extend(
            GryfTemperature(hub, module, channel) for channel in range(1, module.temperatures + 1)
        )
        entities.extend(
            GryfLegacyInputSensor(hub, module, channel, config)
            for channel in range(1, module.inputs + 1)
            if (config := legacy_entity_config(hub, module, "input", channel))
        )
    async_add_entities(entities)


class GryfExpertSession(SensorEntity):
    _attr_should_poll = False
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_icon = "mdi:lan-connect"
    _attr_name = "GRYFEXPERT — sesja serwisowa"

    def __init__(self, hub):
        self.hub = hub
        self._attr_unique_id = f"{hub.entry.unique_id or hub.entry.entry_id}_expert_session"

    @property
    def native_value(self):
        if self.hub.bridge.flash.pending:
            return "flashing" if self.hub.bridge.flash.active else "recovery_required"
        if self.hub.client.service_active:
            return "active"
        return "ready" if self.hub.bridge.server else "disabled"

    @property
    def extra_state_attributes(self):
        return {"pending_target": self.hub.bridge.flash.pending or None}

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        self.async_on_remove(self.hub.subscribe(self.async_write_ha_state))


class GryfTemperature(GryfEntity, SensorEntity):
    _attr_device_class = SensorDeviceClass.TEMPERATURE
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS

    def __init__(self, hub, module, channel):
        super().__init__(hub, module, f"temperature_{channel}", f"Temperatura {channel}")
        self.channel = channel

    @property
    def available(self):
        value = self.module_state.temperatures.get(self.channel)
        return super().available and value is not None and time.monotonic() - value[1] <= 60

    @property
    def native_value(self):
        value = self.module_state.temperatures.get(self.channel)
        return value[0] if value else None


class GryfFirmware(GryfEntity, SensorEntity):
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_icon = "mdi:chip"

    def __init__(self, hub, module):
        super().__init__(hub, module, "firmware", "Firmware")

    @property
    def native_value(self):
        return self.module.firmware
