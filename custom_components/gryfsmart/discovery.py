"""Read-only W5500 gateway discovery on selected IPv4 interfaces."""

import asyncio
import re
import socket
from collections import Counter
from collections.abc import Iterable
from contextlib import ExitStack
from dataclasses import dataclass, replace
from ipaddress import IPv4Address, IPv4Interface, IPv4Network

DISCOVERY_PORT = 5001
_PROBE = b"GRYF-DISCOVER"
_SHARED_MAC = "02:47:52:06:06:01"
_MINI = "ETH-Mini-0404T"
_ETH = "ETH0606T"
_MAX_ENDPOINTS = 512


@dataclass(frozen=True, slots=True)
class Gateway:
    """An advertised TCP endpoint. Verify the identity over TCP before adoption."""

    model: str
    mac: str
    ip: str
    port: int
    stable_mac: bool
    invalid_dns: bool = False
    duplicate_ip: bool = False
    duplicate_mac: bool = False
    link: bool = True
    ip_ok: bool = True

    @property
    def conflict(self) -> bool:
        return self.duplicate_ip or self.duplicate_mac

    @property
    def usable(self) -> bool:
        return (
            self.stable_mac and self.link and self.ip_ok and not self.invalid_dns
            and not self.conflict
        )


def _host(address: IPv4Address) -> bool:
    return 0 < address.packed[0] < 224 and not address.is_loopback


def _number(text: str) -> int:
    if not text.isascii() or not text.isdecimal() or len(text) > 5:
        raise ValueError
    return int(text)


def parse_response(data: bytes) -> Gateway | None:
    """Parse either a NET=1 report or a Mini-specific MINI=1 datagram."""
    if len(data) > 512 or not data.startswith((b"NET=1,", b"MINI=1,")):
        return None
    mini = data.startswith(b"MINI=")
    fields = {}
    try:
        for item in data.decode("ascii").rstrip("\r\n").split(","):
            if not mini and item == "STATIC" and item not in fields:
                fields[item] = "1"
                continue
            key, sep, value = item.partition("=")
            if not sep or not key or key in fields or not item.isprintable():
                return None
            fields[key] = value
        if any(fields[k] not in ("0", "1") for k in ("LINK", "IP_OK", "SAVED")):
            return None
        if "N" in fields and not re.fullmatch(r"[0-9A-Fa-f]{8}", fields["N"]):
            return None
        mac = fields["MAC"].lower()
        if not re.fullmatch(r"(?:[a-f0-9]{2}:){5}[a-f0-9]{2}", mac):
            return None
        first = int(mac[:2], 16)
        if first & 1 or mac == "00:00:00:00:00:00":
            return None
        if mini:
            if (
                fields["MODEL"] != _MINI or _number(fields["FW"]) < 11
                or first & 3 != 2 or fields["TCP"] != "5002"
                or fields["FACTORY"] not in ("0", "1")
                or fields.keys() & {"NET", "PORTSAVED", "HTTP", "SERVICE"}
            ):
                return None
            model, port, stable = _MINI, 5002, fields["FACTORY"] == "1"
        else:
            if (
                fields.keys() & {"MINI", "FACTORY"} or fields.get("MODEL", _ETH) != _ETH
                or fields.get("PORTSAVED", "0") not in ("0", "1")
                or fields.get("HW", "1") not in ("0", "1")
            ):
                return None
            ports = [_number(fields.get(k, v)) for k, v in (
                ("TCP", "5000"), ("SERVICE", "5002"), ("HTTP", "80")
            )]
            if len(set(ports)) < 3 or any(p == DISCOVERY_PORT or not 1 <= p <= 65535 for p in ports):
                return None
            model, port, stable = _ETH, ports[0], mac != _SHARED_MAC
        ip = IPv4Address(fields["IP"])
        mask = IPv4Address(fields["MASK"])
        subnet = IPv4Network((ip, int(mask).bit_count()), strict=False)
        if mask != subnet.netmask or not 1 <= subnet.prefixlen <= 30 or not _host(ip):
            return None
        reserved = (subnet.network_address, subnet.broadcast_address)
        if ip in reserved:
            return None
        gw = IPv4Address(fields["GW"])
        if int(gw) and (gw == ip or gw not in subnet or gw in reserved or not _host(gw)):
            return None
        try:
            dns = IPv4Address(fields["DNS"])
            invalid_dns = bool(int(dns)) and not _host(dns)
        except ValueError:
            # Keep the device visible for correction in GRYFEXPERT.
            invalid_dns = True
        return Gateway(
            model, mac, str(ip), port, stable, invalid_dns,
            link=fields["LINK"] == "1",
            ip_ok=fields["IP_OK"] == "1" and fields.get("HW", "1") == "1",
        )
    except (KeyError, ValueError):
        return None


def _targets(interface: IPv4Interface) -> tuple[str, ...]:
    if interface.ip.is_loopback:
        return (str(interface.ip),)
    # A device with an address from a previous installation may only respond
    # to the limited broadcast, even on the same physical Ethernet segment.
    return tuple(dict.fromkeys(("255.255.255.255", str(interface.network.broadcast_address))))


async def _listen(sock, port, loopback, found):
    loop = asyncio.get_running_loop()
    while len(found) <= _MAX_ENDPOINTS:
        # A continuously readable socket must not starve the scan timeout.
        await asyncio.sleep(0)
        try:
            data, (host, source_port) = await loop.sock_recvfrom(sock, 513)
        except OSError:
            return
        if source_port != port:
            continue
        entry = parse_response(data)
        if entry and (entry.ip == host or (loopback and IPv4Address(host).is_loopback)):
            found[(entry.model, entry.mac, entry.ip, entry.port, entry.stable_mac)] = entry


async def _scan(interface, port, timeout, found):
    loop = asyncio.get_running_loop()
    with ExitStack() as stack:
        # W5500 broadcasts the reply to the *source port*. A socket bound to
        # a specific local IP can miss those broadcasts on Linux. Keep a second
        # wildcard listener on that ephemeral port, and accept unicast on TX.
        tx = stack.enter_context(socket.socket(socket.AF_INET, socket.SOCK_DGRAM))
        tx.setblocking(False)
        sockets = [tx]
        source_port = 0
        local = interface.ip.is_loopback
        if not local:
            rx = stack.enter_context(socket.socket(socket.AF_INET, socket.SOCK_DGRAM))
            rx.setblocking(False)
            for sock in (rx, tx):
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            rx.bind(("0.0.0.0", 0))
            source_port = rx.getsockname()[1]
            sockets.append(rx)
            tx.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        tx.bind((str(interface.ip), source_port))
        async with asyncio.TaskGroup() as group:
            readers = [group.create_task(_listen(s, port, local, found)) for s in sockets]
            # Mini throttles discovery replies for 500 ms after a request.
            for _ in range(2):
                sent = False
                for target in _targets(interface):
                    try:
                        await loop.sock_sendto(tx, _PROBE, (target, port))
                        sent = True
                    except OSError:
                        continue
                if not sent:
                    break
                await asyncio.sleep(timeout / 2)
            for reader in readers:
                reader.cancel()


async def discover(
    adapters: Iterable[tuple[str, int]], *, timeout: float = 1.8, port: int = DISCOVERY_PORT
) -> list[Gateway]:
    """Scan (IPv4 address, prefix length) pairs without changing gateway settings.

    Duplicate IPs/MACs remain visible for diagnostics. Only use entries with
    usable=True for automatic configuration or reconnection.
    """
    if timeout <= 0 or not 1 <= port <= 65535:
        return []
    interfaces = set()
    for address, prefix in adapters:
        try:
            interface = IPv4Interface((address, prefix))
        except (ValueError, TypeError):
            continue
        if interface.ip.is_loopback or (
            _host(interface.ip) and 1 <= interface.network.prefixlen <= 30
            and interface.ip not in (interface.network.network_address, interface.network.broadcast_address)
        ):
            interfaces.add(interface)
    found = {}

    async def probe(interface):
        try:
            await _scan(interface, port, timeout, found)
        except OSError:
            # An adapter can disappear between the HA snapshot and bind().
            return

    async with asyncio.TaskGroup() as group:
        for interface in interfaces:
            group.create_task(probe(interface))
    if len(found) > _MAX_ENDPOINTS:
        # An incomplete inventory cannot reliably rule out conflicts.
        return []
    macs = Counter(g.mac for g in found.values())
    ips = Counter(g.ip for g in found.values())
    ips.update(str(interface.ip) for interface in interfaces)
    return [
        replace(g, duplicate_ip=ips[g.ip] > 1, duplicate_mac=macs[g.mac] > 1)
        for g in sorted(found.values(), key=lambda g: (g.mac, g.ip, g.model, g.port))
    ]
