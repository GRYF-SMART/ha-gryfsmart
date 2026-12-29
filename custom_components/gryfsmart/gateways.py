"""Discover local branches without opening unsolicited TCP sessions."""

import asyncio
import logging
import time
from datetime import timedelta

from .const import DEFAULT_PORT, DOMAIN, MINI_MODELS
from .discovery import Gateway, discover
from .protocol import ProtocolError

_LOGGER = logging.getLogger(__name__)
CACHE = f"{DOMAIN}_gateways"
COMMON_MAC = "02:47:52:06:06:01"


def options(entry):
    return dict(entry.data) | dict(entry.options)


def mac_id(mac):
    return "mac_" + mac.lower().replace(":", "")


def route(settings):
    if settings.get("connection") != "ethernet":
        return None
    return (settings.get("host", "").lower().rstrip("."), settings.get("port", DEFAULT_PORT))


def bound_mac(entry):
    settings = options(entry)
    if not route(settings):
        return None
    mac = settings.get("gateway_mac") or getattr(
        getattr(getattr(entry, "runtime_data", None), "client", None), "gateway_mac", None
    )
    return mac.lower() if mac else None


def find_owner(entries, device):
    """Match only by individual MAC, never by IP alone."""
    owners = [e for e in entries if bound_mac(e) == device.mac or e.unique_id == mac_id(device.mac)]
    if not device.usable or len(owners) > 1:
        raise ProtocolError("Brak indywidualnego MAC, konflikt lub błąd konfiguracji bramki.")
    owner = owners[0] if owners else None
    if owner:
        if getattr(owner, "disabled_by", None) or getattr(owner, "source", "") == "ignore":
            raise ProtocolError("Ten wpis jest wyłączony lub pominięty.")
        if not route(options(owner)) or bound_mac(owner) not in (None, device.mac):
            raise ProtocolError("Wpis z tym identyfikatorem korzysta z innego połączenia.")
        model = options(owner).get("gateway_model")
        alias = model in MINI_MODELS and device.model == "ETH-Mini-0404T"
        if model and model != device.model and not alias:
            raise ProtocolError("Inny model bramki pod tym samym MAC.")
    if any(route(options(e)) == (device.ip, device.port) and e is not owner for e in entries):
        raise ProtocolError("Połączenie należy już do innej gałęzi.")
    return owner


def connection_info(entry, hub, devices):
    settings = options(entry)
    endpoint = route(settings)
    client = getattr(hub, "client", None)
    root = getattr(client, "modules", {}).get(1)
    mac = bound_mac(entry)
    matches = [
        d for d in devices if endpoint and
        (d.mac == mac if mac else (d.ip, d.port) == endpoint)
    ]
    match = matches[0] if matches else None
    return {
        "host": endpoint[0] if endpoint else None,
        "port": endpoint[1] if endpoint else None,
        "model": getattr(root, "display_model", None) or settings.get("gateway_model"),
        "firmware": getattr(root, "firmware", None),
        "mac": mac or (match.mac if match else None),
        "stable_mac": bool(mac and mac != COMMON_MAC and (not match or match.stable_mac)),
        "duplicate_mac": any(d.duplicate_mac for d in matches),
        "duplicate_ip": any(d.duplicate_ip for d in matches),
        "invalid_dns": any(d.invalid_dns for d in matches),
        "connected": bool(client and client.connected),
        "discovered_ip": match.ip if match and not match.conflict else None,
        "module_count": len(getattr(client, "modules", {})),
    }


async def enabled_interfaces(hass):
    from homeassistant.components import network

    return [(v4["address"], v4["network_prefix"])
            for adapter in await network.async_get_adapters(hass) if adapter["enabled"]
            for v4 in adapter["ipv4"]]


class GatewayManager:
    """One bounded discovery per HA instance, including concurrent entry setup."""

    def __init__(self, hass):
        self.hass = hass
        self.lock = asyncio.Lock()
        self.devices = []
        self.last = float("-inf")
        self.started = False

    async def scan(self, fresh=False):
        now = time.monotonic()
        async with self.lock:
            if self.last < now and (fresh or now - self.last > 12):
                try:
                    self.devices = await discover(await enabled_interfaces(self.hass))
                except (KeyError, OSError) as err:
                    _LOGGER.debug("Gateway discovery unavailable: %s", err)
                    self.devices = []
                self.last = time.monotonic()
            return self.devices

    async def verify(self, client, module, *, fresh=True):
        """ETH provides its MAC over TCP. Mini advertises its factory MAC only on UDP."""
        settings = client.settings
        if not route(settings):
            return
        expected = (settings.get("gateway_mac") or "").lower()
        expected_model = settings.get("gateway_model")
        if (expected or expected_model or module.gateway) and (not module.gateway or module.id != 1):
            raise ProtocolError("Bramka musi mieć ID 1.")
        if expected_model and not module.labels_match(expected_model):
            raise ProtocolError("Zmieniono model bramki.")
        if module.model == "ETH-Mini-0404T" and int(module.firmware) >= 11:
            peer = client.writer.get_extra_info("peername") if client.writer else None
            ip = peer[0] if peer else settings["host"]
            matches = [d for d in await self.scan(fresh=fresh) if d.ip == ip]
            if matches and (len(matches) != 1 or matches[0].conflict
                            or (matches[0].model, matches[0].port) != (module.model, route(settings)[1])):
                raise ProtocolError("Konflikt IP, MAC lub portu bramki.")
            client.gateway_mac = matches[0].mac if matches and matches[0].stable_mac else None
        if expected and expected != client.gateway_mac:
            raise ProtocolError("Nie potwierdzono przypisanego adresu MAC bramki.")

    async def offer(self, _now=None):
        """Only HA administrators can finish the proposed config flow."""
        from homeassistant import config_entries

        entries = self.hass.config_entries.async_entries(DOMAIN)
        if not entries:
            return
        for device in await self.scan():
            try:
                owner = find_owner(entries, device)
            except ProtocolError:
                continue
            if owner and (route(options(owner)) == (device.ip, device.port)
                          or getattr(getattr(getattr(owner, "runtime_data", None), "client", None), "connected", False)):
                continue
            await self.hass.config_entries.flow.async_init(
                DOMAIN, context={"source": config_entries.SOURCE_DISCOVERY}, data=device
            )

    def start(self):
        if self.started:
            return
        from homeassistant.helpers.event import async_track_time_interval
        from homeassistant.helpers.start import async_at_start

        self.started = True

        async def first_scan(hass):
            await self.offer()

        async_at_start(self.hass, first_scan)
        async_track_time_interval(self.hass, self.offer, timedelta(minutes=5))


def manager(hass) -> GatewayManager:
    if CACHE not in hass.data:
        hass.data[CACHE] = GatewayManager(hass)
    return hass.data[CACHE]


def fresh_device(devices, expected: Gateway):
    for device in devices:
        if device == expected and device.usable:
            return device
    raise ProtocolError("Brama zmieniła adres lub nie odpowiada. Wyszukaj ponownie.")
