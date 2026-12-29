"""Gateway discovery using isolated loopback UDP and wire-format fixtures."""

import asyncio
import importlib
import socket
import unittest
from ipaddress import IPv4Interface
from unittest.mock import patch

from .support import name

d = importlib.import_module(name + ".discovery")
ETH = (
    b"NET=1,MAC=02:14:25:36:47:AB,IP=192.168.1.200,MASK=255.255.255.0,"
    b"GW=192.168.1.1,DNS=192.168.1.1,STATIC,HW=1,LINK=1,IP_OK=1,SAVED=1,"
    b"TCP=5000,SERVICE=5002,HTTP=80,PORTSAVED=0,N=00010001"
)
MINI = (
    b"MINI=1,MODEL=ETH-Mini-0404T,FW=12,MAC=02:FF:EE:DD:CC:BB,IP=10.1.2.3,"
    b"MASK=255.255.0.0,GW=10.1.0.1,DNS=0.0.0.0,LINK=1,IP_OK=1,SAVED=0,"
    b"TCP=5002,FACTORY=1,N=00000000"
)


class ReportTests(unittest.TestCase):
    def test_application_ports_and_mac(self):
        self.assertEqual(
            d.parse_response(ETH + b"\r\n"),
            d.Gateway("ETH0606T", "02:14:25:36:47:ab", "192.168.1.200", 5000, True),
        )
        self.assertEqual(
            d.parse_response(MINI),
            d.Gateway("ETH-Mini-0404T", "02:ff:ee:dd:cc:bb", "10.1.2.3", 5002, True),
        )
        custom = ETH.replace(b"TCP=5000", b"TCP=65123").replace(b"SERVICE=5002", b"SERVICE=5600")
        self.assertEqual(d.parse_response(custom).port, 65123)
        # Discovery existed before signed UDP administration.
        self.assertTrue(d.parse_response(ETH.split(b",N=")[0]).usable)
        self.assertTrue(d.parse_response(MINI.split(b",N=")[0].replace(b"FW=12", b"FW=11")).usable)
        self.assertTrue(d.parse_response(ETH.split(b",TCP=")[0]).usable)

    def test_unstable_mac_is_diagnostic_only(self):
        for data in (
            ETH.replace(b"02:14:25:36:47:AB", b"02:47:52:06:06:01"),
            MINI.replace(b"FACTORY=1", b"FACTORY=0"),
        ):
            gateway = d.parse_response(data)
            self.assertFalse(gateway.stable_mac)
            self.assertFalse(gateway.usable)

    def test_invalid_dns_and_pending_ip_remain_visible(self):
        for value in (b"127.0.0.1", b"255.255.255.255", b"300.1.1.1", b"1.2"):
            result = d.parse_response(MINI.replace(b"DNS=0.0.0.0", b"DNS=" + value))
            self.assertTrue(result.invalid_dns)
            self.assertFalse(result.usable)
        for field in (b"IP_OK", b"LINK", b"HW"):
            result = d.parse_response(ETH.replace(field + b"=1", field + b"=0"))
            self.assertFalse(result.usable)

    def test_reject_ambiguous_frames(self):
        for data in (
            b"GRYF-DISCOVER", b"", b"NET=2," + ETH, b"\xff" + MINI, ETH + b"\x00",
            ETH + b",IP=10.0.0.1", ETH + b",MINI=1", MINI + b",NET=1", ETH + b",FACTORY=1",
            ETH + b",MODEL=R0808", MINI + b",SERVICE=5002", ETH + b",TCP=1",
            MINI.replace(b"MINI=1", b"NET=1"), MINI.replace(b"FW=12", b"FW=10"),
            MINI.replace(b"0404T", b"0405T"), MINI.replace(b"FACTORY=1", b"FACTORY=2"),
            MINI.replace(b"LINK=1", b"LINK=y"), MINI.replace(b"02:FF", b"00:FF"),
            MINI.replace(b"TCP=5002", b"TCP=5000"), ETH.replace(b"N=00010001", b"N=bad"),
            ETH.replace(b"TCP=5000", b"TCP=5001"), ETH.replace(b"TCP=5000", b"TCP=5002"),
            ETH.replace(b"HTTP=80", b"HTTP=0"), ETH.replace(b"SERVICE=5002", b"SERVICE=65536"),
            ETH.replace(b"GW=192.168.1.1", b"GW=10.0.0.1"), ETH.replace(b"255.255.255.0", b"0.0.0.0"),
            ETH.replace(b"255.255.255.0", b"255.0.255.0"), ETH.replace(b".200,", b".255,"),
            ETH.replace(b".200,", b".0,"), ETH.replace(b".200,", b".1,"),
            ETH.replace(b"192.168.1.200", b"127.0.0.1"), ETH + b",EXTRA=" + b"x"*512,
            ETH.replace(b"02:14:25:36:47:AB", b"00:00:00:00:00:00"),
            ETH.replace(b"02:14:", b"01:14:"), ETH.replace(b"02:14:", b"02:Z9:"),
        ):
            with self.subTest(data=data):
                self.assertIsNone(d.parse_response(data))

    def test_per_interface_broadcast_calculation(self):
        self.assertEqual(d._targets(IPv4Interface("127.0.0.1/8")), ("127.0.0.1",))
        self.assertEqual(
            d._targets(IPv4Interface("172.16.4.77/21")), ("255.255.255.255", "172.16.7.255")
        )


class Peer(asyncio.DatagramProtocol):
    def __init__(self, packets):
        self.packets = packets
        self.requests = []

    def connection_made(self, transport):
        self.transport = transport

    def datagram_received(self, data, addr):
        self.requests.append(data)
        for packet in self.packets:
            self.transport.sendto(packet, addr)
        # An unrelated sender on the same host but another port must be ignored.
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as other:
            other.bind(("127.0.0.1", 0))
            other.sendto(ETH.replace(b".200,", b".209,"), addr)


class DiscoveryTests(unittest.IsolatedAsyncioTestCase):
    async def scan(self, packets):
        loop = asyncio.get_running_loop()
        transport, peer = await loop.create_datagram_endpoint(
            lambda: Peer(packets), local_addr=("127.0.0.1", 0)
        )
        try:
            port = transport.get_extra_info("sockname")[1]
            local = ("127.0.0.1", 8)
            result = await d.discover([local, local], port=port, timeout=0.2)
            self.assertEqual(peer.requests, [b"GRYF-DISCOVER"] * 2)
            return result
        finally:
            transport.close()

    async def test_real_loopback_only_and_repeated_packets(self):
        result = await self.scan([b"", b"NETERROR=1", ETH, MINI, ETH, MINI])
        self.assertEqual(result, [d.parse_response(ETH), d.parse_response(MINI)])
        self.assertTrue(all(g.usable for g in result))

    async def test_conflicts_not_adopted(self):
        conflict = MINI.replace(b"10.1.2.3", b"192.168.1.200").replace(b"10.1.0.1", b"192.168.1.1")
        result = await self.scan([ETH, conflict, ETH.replace(b".200,", b".201,")])
        self.assertEqual(len(result), 3)
        self.assertTrue(all(g.conflict and not g.usable for g in result))
        self.assertEqual(sum(g.duplicate_ip for g in result), 2)
        self.assertEqual(sum(g.duplicate_mac for g in result), 2)

    async def test_inconsistent_port_not_chosen(self):
        result = await self.scan([ETH, ETH.replace(b"TCP=5000", b"TCP=5500")])
        self.assertEqual(len(result), 2)
        self.assertTrue(all(g.conflict and not g.usable for g in result))

    async def test_partial_inventory_not_used(self):
        with patch.object(d, "_MAX_ENDPOINTS", 1):
            self.assertEqual(await self.scan([ETH, MINI]), [])

    async def test_cancel_releases_socket(self):
        loop = asyncio.get_running_loop()
        transport, peer = await loop.create_datagram_endpoint(
            lambda: Peer([]), local_addr=("127.0.0.1", 0)
        )
        try:
            port = transport.get_extra_info("sockname")[1]
            started = asyncio.Event()
            captured = []
            listen = d._listen

            async def observe(sock, *args):
                captured.append(sock)
                started.set()
                await listen(sock, *args)

            with patch.object(d, "_listen", observe):
                scan = asyncio.create_task(d.discover([("127.0.0.1", 8)], port=port))
                await asyncio.wait_for(started.wait(), 1)
                scan.cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await scan
            self.assertTrue(captured)
            self.assertTrue(all(s.fileno() == -1 for s in captured))
            self.assertTrue(all(data == b"GRYF-DISCOVER" for data in peer.requests))
        finally:
            transport.close()

    async def test_multiple_adapters_with_one_unavailable(self):
        # No physical adapters are opened in this test.
        seen = set()

        async def fake(interface, port, timeout, found):
            self.assertEqual(port, 5001)
            seen.add(str(interface))
            if str(interface.ip) == "10.0.0.9":
                raise OSError("address no longer assigned")
            found["test"] = d.parse_response(ETH)

        with patch.object(d, "_scan", fake):
            self.assertEqual(await d.discover([]), [])
            result = await d.discover([
                ("10.0.0.9", 24), ("192.168.17.10", 24), ("192.168.17.10", 24),
                ("10.0.0.0", 24), ("::1", 128), ("broken", 24), ("224.0.0.10", 24),
            ])
            self.assertEqual(seen, {"10.0.0.9/24", "192.168.17.10/24"})
            local = await d.discover([("192.168.1.200", 24)])
            self.assertTrue(local[0].duplicate_ip)
            self.assertFalse(local[0].usable)
        self.assertEqual(result, [d.parse_response(ETH)])
