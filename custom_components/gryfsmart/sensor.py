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
        entities.append(GryfLink(hub, module))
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


class GryfLink(GryfEntity, SensorEntity):
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_icon = "mdi:lan-check"

    def __init__(self, hub, module):
        super().__init__(hub, module, "communication", "Komunikacja")
        self._next_sample = 0
        self._sample = {}

    @property
    def available(self):
        return True

    @property
    def native_value(self):
        client = self.hub.client
        if client.service_active or client.recovery_pending:
            return "service"
        if self.module_state.mismatch:
            return "mismatch"
        if not client.connected or not self.module_state.online:
            return "offline"
        return "partial" if client.health[self.module.id].failed else "online"

    @property
    def extra_state_attributes(self):
        if time.monotonic() >= self._next_sample:
            self._next_sample = time.monotonic() + 60
            health = self.hub.client.health[self.module.id]
            self._sample = dict(self.hub.client.monitor.metrics(self.module.id),
                                last_response=health.received, uart=dict(health.uart),
                                watchdog=health.history[0].get("WDT") if health.history else None,
                                missing=sorted(q.command for q in health.failed))
        return self._sample


class GryfFirmware(GryfEntity, SensorEntity):
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_icon = "mdi:chip"

    def __init__(self, hub, module):
        super().__init__(hub, module, "firmware", "Firmware")

    @property
    def native_value(self):
        return self.module.firmware
