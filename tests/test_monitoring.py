"""Pair a real Cloud preview with a fake server, store and transport. No credentials or hardware."""

import asyncio
import copy
import importlib
import json
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock

from .support import name, protocol
from .test_cloud import HTTP, PROJECT_ID, Hub, cloud, project

monitor = importlib.import_module(name + ".monitoring")
CLOUD = "a" * 64
UPLOAD = "b" * 64


class Store:
    data = None
    fail = False

    async def async_load(self):
        return copy.deepcopy(self.data)

    async def async_save(self, data):
        if self.fail:
            raise OSError("disk")
        self.data = copy.deepcopy(data)


class MonitorTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.entries = {}
        self.hass = SimpleNamespace(data={cloud.KEY: {"entries": self.entries}}, is_running=True)
        self.http = HTTP()
        self.cloud = cloud.CloudManager(self.hass, self.http)
        self.hass.data[cloud.KEY]["cloud"] = self.cloud
        self.admin = SimpleNamespace(id="user1", is_admin=True)
        self.store = Store()
        self.report = AsyncMock(return_value=("ok", True, True))
        self.service = monitor.Monitoring(self.hass, self.store, self.report)
        await self.service.load()
        self.hub = self.add("a")
        self.http.add({"user": {"id": "10", "username": "admin"}, "token": CLOUD})
        await self.cloud.handle(SimpleNamespace(user=self.admin),
                                {"action": "login", "login": "test", "password": "test"})
        self.preview = await self.open("a")
        self.result = {"ok": True, "project_id": "42", "revision": 3, "uuid": PROJECT_ID,
                       "name": "Dom i ogród"}

    def add(self, entry):
        hub = Hub()
        hub.entry = SimpleNamespace(entry_id=entry, async_create_background_task=(
            lambda hass, coro, title: asyncio.create_task(coro, name=title)))
        self.entries[entry] = (hub.entry, hub)
        self.service.attach(hub)
        return hub

    async def open(self, entry, rev=3):
        self.http.add({"project": {"id": "42", "local_uuid": PROJECT_ID, "current_revision": 3}})
        self.http.add({"project": project(), "version": {"revision": rev, "schema_version": 1}})
        preview = await self.cloud.handle(SimpleNamespace(user=self.admin),
                                          {"action": "preview", "project": PROJECT_ID,
                                           "entry": entry, "revision": rev})
        return preview["token"]

    async def call(self, action="enable", entry="a", user=None, **extra):
        if action == "enable":
            extra.setdefault("token", self.preview)
        return await self.service.handle(user or self.admin, {"action": action, "entry": entry, **extra})

    async def asyncTearDown(self):
        for _, hub in self.entries.values():
            await self.service.detach(hub)

    async def test_default_off_automatic_private_resume_without_cloud(self):
        self.assertEqual((await self.call("status"))["state"], "off")
        self.report.assert_not_called()
        self.http.add(self.result)
        result = await self.call()
        await asyncio.sleep(0)
        secret = self.store.data["a"]["key"]
        method, url, options = self.http.calls[-1]
        self.assertEqual((method, url), ("POST", monitor.PAIR_URL))
        self.assertFalse(options["allow_redirects"])
        self.assertEqual(options["headers"], {"X-Gryf-Cloud": CLOUD, "X-Gryf-Token": secret})
        self.assertEqual(options["json"], {"action": "create", "uuid": PROJECT_ID,
                                          "revision": 3, "project_id": "42"})
        self.assertRegex(secret, "^[a-f0-9]{64}$")
        self.assertNotIn(secret, json.dumps(result))
        self.assertNotIn(CLOUD, json.dumps(self.store.data))
        self.assertNotIn("private-hardware", json.dumps(self.store.data))
        self.report.assert_awaited_once_with(self.hass, self.hub, {1: "R0806T"}, secret, True)
        self.assertGreater((await self.call("status"))["last_scan"], 0)
        self.cloud.clear()
        self.assertEqual((await self.call("pause"))["state"], "paused")
        await self.service.detach(self.hub)
        self.service = monitor.Monitoring(self.hass, self.store, self.report)
        await self.service.load()
        self.service.attach(self.hub)
        self.assertIsNone(self.service.live["a"].task)
        await self.call("resume")
        await asyncio.sleep(0)
        self.assertEqual(self.report.await_count, 2)
        await self.service.detach(self.hub)
        self.service.attach(self.hub)
        await asyncio.sleep(0)
        self.assertEqual(self.report.await_count, 3)
        self.assertEqual(len(self.http.calls), 4)
        await self.service.detach(self.hub)
        await self.service.remove("a")
        self.assertNotIn("a", self.store.data)
        self.assertEqual(self.store.data["detached:42"]["state"], "paused")

    async def test_detached_recovery_requires_owner_and_verify(self):
        self.http.add(self.result)
        await self.call()
        key = self.store.data["a"]["key"]
        await self.service.detach(self.hub)
        await self.service.remove("a")
        self.add("b")
        self.report.reset_mock()
        preview = await self.open("b")
        self.http.add(status=403)
        with self.assertRaises(monitor.MonitoringError):
            await self.call(entry="b", token=preview)
        self.report.assert_not_called()
        self.http.add(self.result)
        await self.call(entry="b", token=preview)
        self.assertEqual(self.http.calls[-1][2]["json"]["action"], "verify")
        self.assertEqual(self.store.data["b"]["key"], key)
        self.assertNotIn("detached:42", self.store.data)

    async def test_new_project_after_interrupted_create(self):
        self.http.responses.append(TimeoutError())
        with self.assertRaises(monitor.MonitoringError):
            await self.call()
        key = self.store.data["a"]["key"]
        other = self.cloud.prepare("user1", "a", project(), 3, cloud_id="43")
        self.http.add({**self.result, "project_id": "43"})
        await self.call(token=other["token"])
        self.assertEqual(self.store.data["detached:42"]["key"], key)
        self.assertNotEqual(self.store.data["a"]["key"], key)
        self.assertEqual(self.store.data["a"]["project_id"], "43")

    async def test_reconfigure_only_after_pause_and_for_same_project(self):
        self.http.add(self.result)
        await self.call()
        first = self.store.data["a"]["key"]
        await self.call("pause")
        self.hub.client.modules[3] = protocol.Module(3, "R0808", "38")
        updated = project()
        updated["devices"].append({"id": 3, "model": "R0808"})
        wrong = self.cloud.prepare("user1", "a", updated, 4, cloud_id="55")
        with self.assertRaises(monitor.MonitoringError):
            await self.call(token=wrong["token"])
        self.assertEqual(self.store.data["a"]["state"], "paused")
        right = self.cloud.prepare("user1", "a", updated, 4, cloud_id="42")
        self.http.add({**self.result, "revision": 4})
        await self.call(token=right["token"])
        self.assertEqual(self.http.calls[-1][2]["json"]["action"], "verify")
        self.assertEqual(self.store.data["a"]["key"], first)
        self.assertEqual(self.store.data["a"]["modules"], {"1": "R0806T", "3": "R0808"})

    async def test_network_loss_restart_and_retry_same_secret(self):
        self.http.responses.append(OSError("sensitive details"))
        with self.assertRaisesRegex(monitor.MonitoringError, "Ponów") as err:
            await self.call()
        self.assertNotIn("sensitive", str(err.exception))
        self.assertEqual((await self.call("status"))["state"], "pending")
        key = self.http.calls[-1][2]["headers"]["X-Gryf-Token"]
        await self.service.detach(self.hub)
        self.service = monitor.Monitoring(self.hass, self.store, self.report)
        await self.service.load()
        self.service.attach(self.hub)
        self.report.assert_not_called()
        self.http.add(self.result)
        await self.call()
        self.assertEqual(self.http.calls[-1][2]["headers"]["X-Gryf-Token"], key)
        self.assertEqual(self.store.data["a"]["key"], key)
        self.assertEqual((await self.call("status"))["state"], "running")

    async def test_assigned_does_not_replace_manual_key_verified_before_use(self):
        self.http.add(status=409)
        with self.assertRaisesRegex(monitor.MonitoringError, "Mam już klucz"):
            await self.call()
        self.assertEqual(self.store.data, {})
        with self.assertRaisesRegex(monitor.MonitoringError, "64"):
            await self.call(key="   ")
        self.http.add(status=422)
        with self.assertRaisesRegex(monitor.MonitoringError, "nie pasuje"):
            await self.call(key=UPLOAD)
        self.assertEqual(self.store.data, {})
        self.report.assert_not_called()
        self.http.add(self.result)
        await self.call(key=" " + UPLOAD + " ")
        self.assertEqual(self.http.calls[-1][2]["json"]["action"], "verify")
        self.assertEqual(self.store.data["a"]["key"], UPLOAD)
        self.assertNotIn(UPLOAD, json.dumps(await self.call("status")))

    async def test_admin_owner_preview_and_complete_match(self):
        with self.assertRaises(monitor.MonitoringError):
            await self.call(user=SimpleNamespace(is_admin=False, id="user1"))
        with self.assertRaises(cloud.CloudError):
            await self.call(user=SimpleNamespace(is_admin=True, id="user2"))
        with self.assertRaises(monitor.MonitoringError):
            await self.call(token=await self.open("a", rev=2))
        self.hub.client.modules[3] = protocol.Module(3, "R0808", "38")
        with self.assertRaisesRegex(monitor.MonitoringError, "modułów"):
            await self.call()
        self.assertIsNone(self.store.data)
        self.service.pilot = "a"
        self.assertEqual((await self.call("status"))["state"], "pilot")
        with self.assertRaises(monitor.MonitoringError):
            await self.call()
        self.assertFalse(any(url == monitor.PAIR_URL for _, url, _ in self.http.calls))
        self.report.assert_not_called()

    async def test_server_reply_must_match_exactly_and_store_failure_blocks_create(self):
        self.store.fail = True
        with self.assertRaises(monitor.MonitoringError):
            await self.call()
        self.assertEqual(len(self.http.calls), 3)
        self.store.fail = False
        for payload in ({**self.result, "project_id": "13"}, {**self.result, "revision": 2},
                        {**self.result, "ok": False}, {"error": UPLOAD}):
            self.http.add(payload)
            with self.assertRaises(monitor.MonitoringError) as err:
                await self.call(key=UPLOAD)
            self.assertNotIn(UPLOAD, str(err.exception))
        self.assertIsNone(self.store.data)
        self.report.assert_not_called()

    async def test_cloud_logout_during_request_no_reports(self):
        gate = asyncio.Event()
        resp = self.http.add(self.result, gate=gate)
        task = asyncio.create_task(self.call())
        await resp.started.wait()
        self.cloud.clear()
        gate.set()
        with self.assertRaises(cloud.CloudError):
            await task
        self.assertEqual(self.store.data["a"]["state"], "pending")
        self.report.assert_not_called()

    async def test_duplicate_entries_and_simultaneous_clicks(self):
        self.add("b")
        preview = await self.open("b")
        self.http.add(self.result)
        results = await asyncio.gather(self.call(), self.call(), return_exceptions=True)
        self.assertEqual(results[0]["state"], "running")
        self.assertIsInstance(results[1], monitor.MonitoringError)
        with self.assertRaisesRegex(monitor.MonitoringError, "innej"):
            await self.call(entry="b", token=preview)
        self.assertEqual(sum(url == monitor.PAIR_URL for _, url, _ in self.http.calls), 1)
        self.report.assert_awaited_once()

    async def test_pilot_blocks_on_start_and_after_restart(self):
        self.http.add(self.result)
        await self.call()
        await self.service.detach(self.hub)
        self.report.reset_mock()
        self.hass.data["gryf360_pilot_view"] = {}
        self.service.attach(self.hub)
        await asyncio.sleep(0)
        self.assertEqual((await self.call("status"))["state"], "pilot")
        self.assertIsNone(self.service.live["a"].task)
        self.report.assert_not_called()
