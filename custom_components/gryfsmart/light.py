"""Native LED lights and relay lights preserving original YAML identifiers."""

from typing import ClassVar

from homeassistant.components.light import ColorMode, LightEntity, LightEntityFeature
from homeassistant.exceptions import HomeAssistantError

from .entity import GryfEntity
from .legacy import legacy_entity_config


async def async_setup_entry(hass, entry, async_add_entities):
    hub = entry.runtime_data
    lights = []
    for module in hub.client.modules.values():
        if module.led_channels:
            lights.extend(GryfLed(hub, module, ch) for ch in range(1, module.led_channels + 1))
            # Wiring is unknown. Group entities are opt-in and share the physical channels.
            lights.append(GryfMix(hub, module, 1, 4))
            lights.extend(GryfMix(hub, module, ch, 2) for ch in range(1, 12, 2))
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


def _ticks(kwargs):
    duration = kwargs.get("transition", 0)
    if not 0 <= duration <= 5:
        raise HomeAssistantError("Rampa LED musi mieścić się w zakresie 0-5 sekund")
    return round(duration * 10)


def _percent(brightness):
    return max(1, round(brightness * 100 / 255)) if brightness else 0


class GryfLed(GryfEntity, LightEntity):
    """One dimmer, reporting the real current level throughout a transition."""

    _attr_color_mode = ColorMode.BRIGHTNESS
    _attr_supported_color_modes: ClassVar = {ColorMode.BRIGHTNESS}
    _attr_supported_features = LightEntityFeature.TRANSITION

    def __init__(self, hub, module, channel):
        super().__init__(hub, module, f"led_{channel}", f"PWM {channel}")
        self.channel = channel

    @property
    def available(self):
        return super().available and self.channel in self.module_state.led

    @property
    def brightness(self):
        sample = self.module_state.led.get(self.channel)
        return round(sample[0] * 255 / 100) if sample else None

    @property
    def is_on(self):
        value = self.brightness
        return bool(value) if value is not None else None

    @property
    def extra_state_attributes(self):
        if sample := self.module_state.led.get(self.channel):
            return dict(zip(("percent", "target_percent", "last_percent", "ramping", "frequency_hz"),
                            sample, strict=True))
        return None

    async def async_turn_on(self, **kwargs):
        level = _percent(kwargs["brightness"]) if "brightness" in kwargs else None
        await self.operation(self.hub.client.led(self.module.id, self.channel, [level], _ticks(kwargs)))

    async def async_turn_off(self, **kwargs):
        await self.operation(self.hub.client.led(self.module.id, self.channel, [0], _ticks(kwargs)))


class GryfMix(GryfEntity, LightEntity):
    """An explicitly enabled RGBW quartet or cold/warm pair, sent as one frame."""

    _attr_entity_registry_enabled_default = False
    _attr_supported_features = LightEntityFeature.TRANSITION
    _attr_min_color_temp_kelvin = 2700
    _attr_max_color_temp_kelvin = 6500

    def __init__(self, hub, module, first, count):
        kind = "RGBW" if count == 4 else "CCT"
        super().__init__(hub, module, f"{kind.lower()}_{first}", f"{kind} {first}-{first+count-1}")
        self.first = first
        self.channels = range(first, first + count)
        self._attr_color_mode = ColorMode.RGBW if count == 4 else ColorMode.COLOR_TEMP
        self._attr_supported_color_modes = {self._attr_color_mode}
        self._last = (0, 0, 0, 100) if count == 4 else (50, 50)

    @property
    def available(self):
        return super().available and all(ch in self.module_state.led for ch in self.channels)

    def _values(self, index=0):
        return tuple(self.module_state.led.get(ch, (0, 0))[index] for ch in self.channels)

    def _intensity(self, levels):
        return max(levels) if len(levels) == 4 else min(100, sum(levels))

    @property
    def is_on(self):
        return any(self._values()) if self.available else None

    @property
    def brightness(self):
        return round(self._intensity(self._values()) * 255 / 100) if self.available else None

    @property
    def rgbw_color(self):
        if len(self.channels) != 4:
            return None
        values = self._values()
        if not any(values):
            values = self._last
        return tuple(round(v * 255 / max(values)) for v in values)

    @property
    def color_temp_kelvin(self):
        if len(self.channels) != 2:
            return None
        cold, warm = self._values()
        if not (cold or warm):
            cold, warm = self._last
        return 2700 + round(3800 * cold / (cold + warm))

    async def async_turn_on(self, **kwargs):
        current = self._values(1)
        if not any(current):
            current = self._last
        level = _percent(kwargs["brightness"]) if "brightness" in kwargs else self._intensity(current)
        if len(self.channels) == 4:
            color = kwargs.get("rgbw_color")
            if color is None:
                levels = [round(v * level / max(current)) for v in current]
            else:
                levels = [round(v * level / 255) for v in color]
        else:
            kelvin = kwargs.get("color_temp_kelvin")
            ratio = current[0] / sum(current) if kelvin is None else (kelvin - 2700) / 3800
            cold = round(level * ratio)
            levels = [cold, level - cold]
        await self.operation(self.hub.client.led(self.module.id, self.first, levels, _ticks(kwargs)))
        if any(levels):
            self._last = tuple(levels)

    async def async_turn_off(self, **kwargs):
        previous = self._values(1)
        await self.operation(self.hub.client.led(
            self.module.id, self.first, [0] * len(self.channels), _ticks(kwargs)
        ))
        if any(previous):
            self._last = previous
