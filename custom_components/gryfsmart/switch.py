"""Relay outputs."""

import voluptuous as vol
from homeassistant.components.switch import SwitchEntity
from homeassistant.helpers import entity_platform, service

from .entity import GryfEntity
from .legacy import legacy_entity_config


async def async_setup_entry(hass, entry, async_add_entities):
    if not hasattr(service, "async_register_platform_entity_service"):
        entity_platform.async_get_current_platform().async_register_entity_service(
            "pulse",
            {vol.Required("duration"): vol.All(vol.Coerce(float), vol.Range(min=0.1, max=60))},
            "async_pulse",
        )
    hub = entry.runtime_data
    async_add_entities(
        [GryfRelay(hub, module, channel)
         for module in hub.client.modules.values()
         for channel in range(1, module.outputs + 1)
         if not legacy_entity_config(hub, module, "light", channel)
         or legacy_entity_config(hub, module, "output", channel)]
        + [GryfFlag(hub, module, channel)
           for module in hub.client.modules.values() if module.flags
           for channel in range(1, 9)]
    )


class GryfRelay(GryfEntity, SwitchEntity):
    def __init__(self, hub, module, channel):
        super().__init__(hub, module, f"relay_{channel}", f"Wyjście {channel}")
        self.channel = channel

    @property
    def is_on(self):
        return (
            bool(self.module_state.outputs[self.channel - 1])
            if self.module_state.outputs is not None
            else None
        )

    async def async_turn_on(self, **kwargs):
        await self.operation(self.hub.client.relay(self.module.id, self.channel, True))

    async def async_turn_off(self, **kwargs):
        await self.operation(self.hub.client.relay(self.module.id, self.channel, False))

    async def async_pulse(self, duration):
        await self.operation(self.hub.client.pulse(self.module.id, self.channel, duration))


class GryfFlag(GryfEntity, SwitchEntity):
    """The module's actual volatile flag, confirmed by Flags reports."""

    _attr_icon = "mdi:flag"

    def __init__(self, hub, module, channel):
        super().__init__(hub, module, f"flag_{channel}", f"Flaga {channel}")
        self.channel = channel

    @property
    def is_on(self):
        value = self.module_state.flags
        return bool(value & (1 << (self.channel - 1))) if value is not None else None

    async def async_turn_on(self, **kwargs):
        await self.operation(self.hub.client.flag(self.module.id, self.channel, 1))

    async def async_turn_off(self, **kwargs):
        await self.operation(self.hub.client.flag(self.module.id, self.channel, 2))

    async def async_pulse(self, duration):
        from .protocol import ProtocolError
        raise ProtocolError("Impuls dotyczy wyjść przekaźnikowych")
