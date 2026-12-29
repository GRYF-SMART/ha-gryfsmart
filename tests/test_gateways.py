"""HA-independent gateway matching, cache and TCP/UDP identity checks."""

import asyncio
import importlib
import sys
import unittest
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from .support import client, name, protocol

gateways = importlib.import_module(name + ".gateways")
discovery = importlib.import_module(name + ".discovery")
MINI = gateways.Gateway("ETH-Mini-0404T", "02:22:33:44:55:aa", "192.168.1.201", 5002, True)
ETH = gateways.Gateway("ETH0606T", "02:22:33:44:55:bb", "192.168.1.200", 5000, True)
Error = protocol.ProtocolError


def settings(device):
    return dict(connection="ethernet", host=device.ip, port=device.port,
                gateway_mac=device.mac, gateway_model=device.model)


def entry(device, **options):
    return SimpleNamespace(data=settings(device), options=options, unique_id="manual")


class GatewayMatchingTests(unittest.TestCase):
    def test_old_mini_names_and_serial_reassignment(self):
        old = entry(MINI, gateway_model="ETH-Mini-4T")
        self.assertIs(gateways.find_owner([old], replace(MINI, ip="192.168.1.234")), old)
        old.unique_id = gateways.mac_id(MINI.mac)
        old.options["connection"] = "serial"
        with self.assertRaises(Error):
            gateways.find_owner([old], MINI)

    def test_move_by_mac_without_changing_entry(self):
        mini = entry(MINI)
        moved = replace(MINI, ip="192.168.1.225")
        self.assertIs(gateways.find_owner([entry(ETH), mini], moved), mini)
        self.assertEqual(mini.data["host"], MINI.ip)
        self.assertIsNone(gateways.find_owner([entry(ETH)], moved))
        with self.assertRaises(Error):
            gateways.find_owner([mini], replace(MINI, mac="02:10:20:30:40:50"))
        with self.assertRaises(Error):
            gateways.find_owner([mini, entry(ETH, host=moved.ip, port=moved.port)], moved)
        with self.assertRaises(Error):
            gateways.find_owner([mini, entry(MINI)], moved)

    def test_normalize_endpoint_and_respect_options(self):
        self.assertEqual(gateways.mac_id(ETH.mac.upper()), "mac_0222334455bb")
        previous = entry(ETH, gateway_mac=ETH.mac.upper())
        self.assertIs(gateways.find_owner([previous], ETH), previous)
        self.assertEqual(gateways.route({"connection": "ethernet", "host": "Dom.Local."}),
                         ("dom.local", 5000))
        hub = entry(ETH, connection="serial")
        self.assertIsNone(gateways.route(gateways.options(hub)))
        self.assertIsNone(gateways.bound_mac(hub))
        self.assertIsNone(gateways.find_owner([hub], ETH))
        hub = entry(ETH, host=MINI.ip, port=MINI.port)
        with self.assertRaises(Error):
            gateways.find_owner([hub], MINI)

    def test_runtime_and_unique_id_of_previous_setup(self):
        hub = entry(ETH, gateway_mac=None)
        hub.runtime_data = SimpleNamespace(client=SimpleNamespace(gateway_mac=ETH.mac))
        moved = replace(ETH, ip="192.168.1.203")
        self.assertIs(gateways.find_owner([hub], moved), hub)
        hub.runtime_data = None
        hub.unique_id = gateways.mac_id(ETH.mac)
        self.assertIs(gateways.find_owner([hub], moved), hub)
        for attr, value in (("disabled_by", "user"), ("source", "ignore")):
            with self.subTest(attr=attr), self.assertRaises(Error):
                with patch.object(hub, attr, value, create=True):
                    gateways.find_owner([hub], moved)
        with self.assertRaises(Error):
            gateways.find_owner([hub], replace(MINI, mac=ETH.mac))

    def test_recheck_before_confirmation(self):
        self.assertEqual(gateways.fresh_device([ETH, MINI], MINI), MINI)
        for field in ("duplicate_mac", "duplicate_ip", "invalid_dns", "stable_mac", "link", "ip_ok"):
            bad = replace(MINI, **{field: not getattr(MINI, field)})
            with self.subTest(field=field):
                with self.assertRaises(Error):
                    gateways.find_owner([], bad)
                with self.assertRaises(Error):
                    gateways.fresh_device([bad], bad)
        for devices in ([], [replace(MINI, ip="192.168.1.213")], [replace(MINI, mac=ETH.mac)]):
            with self.assertRaises(Error):
                gateways.fresh_device(devices, MINI)

    def test_diagnostics_show_move_conflicts_and_runtime(self):
        modules = {1: protocol.Module(1, MINI.model, "12"), 2: protocol.Module(2, "R0806T", "40")}
        hub = SimpleNamespace(client=SimpleNamespace(modules=modules, connected=False))
        moved = replace(MINI, ip="192.168.1.244")
        info = gateways.connection_info(entry(MINI), hub, [ETH, moved])
        self.assertEqual((info["host"], info["port"], info["discovered_ip"]),
                         (MINI.ip, MINI.port, moved.ip))
        self.assertEqual((info["firmware"], info["model"], info["module_count"]),
                         ("12", "ETH Mini 0404T", 2))
        self.assertTrue(info["stable_mac"])
        self.assertFalse(info["connected"])
        conflict = replace(moved, duplicate_mac=True, duplicate_ip=True, invalid_dns=True)
        info = gateways.connection_info(entry(MINI), hub, [conflict])
        self.assertTrue(all(info[k] for k in ("duplicate_mac", "duplicate_ip", "invalid_dns")))
        self.assertIsNone(info["discovered_ip"])
        serial = gateways.connection_info(entry(MINI, connection="serial"), hub, [MINI])
        self.assertIsNone(serial["mac"])
        self.assertIsNone(serial["host"])
        self.assertFalse(serial["stable_mac"])


class GatewayManagerTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.hass = SimpleNamespace(data={})
        self.manager = gateways.manager(self.hass)

    async def test_scan_coalesces_concurrent_calls_refreshes_and_expires(self):
        self.assertIs(gateways.manager(self.hass), self.manager)
        self.assertIsNot(gateways.manager(SimpleNamespace(data={})), self.manager)
        clock = SimpleNamespace(monotonic=Mock(return_value=100))
        started = asyncio.Event()
        finish = asyncio.Event()

        async def scan(_adapters):
            started.set()
            await finish.wait()
            return [MINI]

        interfaces = [("192.168.1.2", 24)]
        with patch.object(gateways, "time", clock), \
                patch.object(gateways, "enabled_interfaces", return_value=interfaces), \
                patch.object(gateways, "discover", side_effect=scan) as probe:
            first = asyncio.create_task(self.manager.scan())
            await asyncio.wait_for(started.wait(), 1)
            second = asyncio.create_task(self.manager.scan(fresh=True))
            await asyncio.sleep(0)
            finish.set()
            self.assertEqual(await asyncio.gather(first, second), [[MINI], [MINI]])
            probe.assert_awaited_once_with(interfaces)
            clock.monotonic.return_value = 110
            self.assertEqual(await self.manager.scan(), [MINI])
            self.assertEqual(probe.await_count, 1)
            clock.monotonic.return_value = 113
            self.assertEqual(await self.manager.scan(), [MINI])
            self.assertEqual(probe.await_count, 2)
            clock.monotonic.return_value = 114
            probe.side_effect = OSError("no interface")
            self.assertEqual(await self.manager.scan(fresh=True), [])
            self.assertEqual(self.manager.devices, [])
            self.assertEqual(probe.await_count, 3)

    async def test_identity_combines_tcp_find_and_udp_factory_mac_for_mini(self):
        conn = client.GryfClient(settings(MINI) | {"host": "mini.local"})
        conn.verify_gateway = self.manager.verify
        conn.request = AsyncMock(return_value="AT+Find=1,12,ETH-Mini-0404T")
        conn.writer = Mock()
        conn.writer.get_extra_info.return_value = (MINI.ip, MINI.port)
        wire = (f"MINI=1,MODEL={MINI.model},FW=12,MAC={MINI.mac.upper()},IP={MINI.ip},"
                "MASK=255.255.255.0,GW=192.168.1.1,DNS=192.168.1.1,LINK=1,IP_OK=1,"
                "SAVED=1,TCP=5002,FACTORY=1,N=00000000")
        parsed = discovery.parse_response(wire.encode("ascii"))
        self.assertEqual(parsed, MINI)
        self.manager.scan = AsyncMock(return_value=[ETH, parsed])
        module = await conn.identity()
        self.assertEqual((module.model, conn.gateway_mac), (MINI.model, MINI.mac))
        self.assertEqual([call.args[0] for call in conn.request.await_args_list], ["AT+Find=0"])
        conn.writer.get_extra_info.assert_called_with("peername")
        for devices in ([], [ETH], [MINI, MINI], [replace(MINI, duplicate_mac=True)],
                        [replace(MINI, duplicate_ip=True)], [replace(MINI, port=5044)],
                        [replace(MINI, model=ETH.model)], [replace(MINI, stable_mac=False)],
                        [replace(MINI, mac=ETH.mac)]):
            self.manager.scan.return_value = devices
            with self.subTest(devices=devices), self.assertRaises(Error):
                await conn.identity()

    async def test_eth_uses_tcp_identity_and_rejects_mismatches(self):
        conn = client.GryfClient(settings(ETH) | {"gateway_mac": ETH.mac.upper()})
        conn.verify_gateway = self.manager.verify
        self.manager.scan = AsyncMock(side_effect=AssertionError("ETH must validate TCP identity"))
        conn.request = AsyncMock(side_effect=[
            "AT+Find=1,46,ETH0606T", f"NET=1,MAC={ETH.mac.upper()},IP={ETH.ip}",
            "AT+Find=1,46,ETH0606T", f"NET=1,MAC={MINI.mac},IP={ETH.ip}",
        ])
        result = await conn.identity()
        self.assertEqual(result.model, ETH.model)
        self.assertEqual(conn.gateway_mac, ETH.mac)
        self.assertEqual([call.args[0] for call in conn.request.await_args_list],
                         ["AT+Find=0", "AT+Net=1"])
        with self.assertRaises(Error):
            await conn.identity()
        for other in (protocol.Module(1, "R0806T", "40"), protocol.Module(2, ETH.model, "46"),
                      protocol.Module(1, MINI.model, "12")):
            with self.subTest(other=other), self.assertRaises(Error):
                await self.manager.verify(conn, other)

    async def test_manual_unbound_mini_and_serial_do_not_invent_mac(self):
        self.manager.scan = AsyncMock(return_value=[replace(MINI, stable_mac=False)])
        conn = client.GryfClient(settings(MINI) | {"gateway_mac": None})
        await self.manager.verify(conn, protocol.Module(1, MINI.model, "11"))
        self.assertIsNone(conn.gateway_mac)
        self.manager.scan.reset_mock()
        await self.manager.verify(conn, protocol.Module(1, MINI.model, "10"))
        serial = client.GryfClient({"connection": "serial", "device": "/dev/tty0"})
        await self.manager.verify(serial, protocol.Module(1, MINI.model, "12"))
        self.manager.scan.assert_not_awaited()

    async def test_manual_ethernet_refuses_an_eth_root_with_wrong_id(self):
        conn = client.GryfClient(dict(connection="ethernet", host=ETH.ip))
        with self.assertRaises(Error):
            await self.manager.verify(conn, protocol.Module(2, ETH.model, "46"))

    async def test_discovery_offers_only_new_and_moved_addresses_without_connecting(self):
        owner = entry(MINI)
        owner.runtime_data = SimpleNamespace(client=SimpleNamespace(connected=False))
        moved = replace(MINI, ip="192.168.1.205")
        entries = [owner]
        start = AsyncMock()
        self.hass.config_entries = SimpleNamespace(
            async_entries=lambda domain: entries, flow=SimpleNamespace(async_init=start))
        stub = SimpleNamespace(config_entries=SimpleNamespace(SOURCE_DISCOVERY="discovery"))
        self.manager.scan = AsyncMock(return_value=[MINI, ETH])
        with patch.dict(sys.modules, {"homeassistant": stub}):
            await self.manager.offer()
            start.assert_awaited_once_with(gateways.DOMAIN, context={"source": "discovery"}, data=ETH)
            start.reset_mock()
            self.manager.scan.return_value = [moved, replace(ETH, duplicate_ip=True)]
            await self.manager.offer()
            start.assert_awaited_once_with(gateways.DOMAIN, context={"source": "discovery"}, data=moved)
            start.reset_mock()
            owner.runtime_data.client.connected = True
            await self.manager.offer()
            start.assert_not_awaited()
            self.manager.scan.reset_mock()
            entries.clear()
            await self.manager.offer()
            self.manager.scan.assert_not_awaited()
        self.assertEqual(owner.data, settings(MINI))
