"""Label import transactions with in-memory HA stores and no transport."""

import asyncio
import copy
import importlib
import json
import unittest
from dataclasses import replace
from types import SimpleNamespace

from .support import name as package_name
from .support import protocol as p

imports = importlib.import_module(package_name + ".branch_import")
labels = importlib.import_module(package_name + ".project_names")


class Hub:
    def __init__(self, key, trace):
        self.key = key
        self.trace = trace
        self.names_lock = asyncio.Lock()
        module = p.Module(1, "R0806T", "40", names={"module": key, "relay_1": "Lampka"})
        self.client = SimpleNamespace(modules={1: module}, settings={"device": key})
        self.saved_names = {"1": {"model": "R0806T", "names": {"module": key}, "groups": {}}}
        self.disk = copy.deepcopy(self.saved_names)
        self.name_store = SimpleNamespace(async_save=self.save)
        self.after_save = self.after_show = None

    def merged_names(self, updates):
        return copy.deepcopy(updates)

    def show_names(self, merged):
        self.trace.append("show " + self.key)
        self.saved_names = merged
        labels.apply_labels(self.client.modules, merged)
        if self.after_show:
            callback, self.after_show = self.after_show, None
            callback()

    async def save(self, data):
        self.trace.append("save " + self.key)
        self.disk = copy.deepcopy(data)
        if self.after_save:
            callback, self.after_save = self.after_save, None
            callback()
        await asyncio.sleep(0)


def session(owner="admin", admin=True):
    return SimpleNamespace(user=SimpleNamespace(id=owner, is_admin=admin))


class BranchImportTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.session = session()
        self.trace = []
        self.entries = {}
        self.configured = []
        self.project = {"schemaVersion": 2, "branches": []}
        self.mapping = {}
        for key in ("b", "a"):  # Deliberately reverse insertion order.
            entry = SimpleNamespace(entry_id=key, title="Stary " + key, data={"connection": "serial"},
                                    options={"device": key, "secret": "DO NOT CACHE"})
            self.configured.append(entry)
            self.entries[key] = (entry, Hub(key, self.trace))
            self.project["branches"].append({
                "id": "branch-" + key, "name": "Nowy " + key, "connection": {"mode": "COM"},
                "devices": [{"id": 1, "model": "R0806T", "name": "Moduł " + key,
                             "temperatureNames": ["Pokój", "Salon"],
                             "configuration": {"rules": ["DO NOT CACHE"]}}],
            })
            self.mapping["branch-" + key] = key
        self.state = {"entries": self.entries, "names_lock": asyncio.Lock()}

        def rename(entry, title):
            self.trace.append("title " + entry.entry_id)
            entry.title = title

        self.hass = SimpleNamespace(config_entries=SimpleNamespace(
            async_entries=lambda domain: self.configured, async_update_entry=rename))

    async def preview(self, **kwargs):
        message = {"action": "branches_preview", "project": self.project, "mapping": self.mapping}
        return await imports.branches_command(self.hass, self.state, self.session, message | kwargs)

    async def apply(self, token, connection=None, **extra):
        return await imports.branches_command(
            self.hass, self.state, connection or self.session,
            {"action": "branches_apply", "token": token, **extra},
        )

    def assert_restored(self):
        for key, (entry, hub) in self.entries.items():
            self.assertEqual(entry.title, "Stary " + key)
            self.assertEqual(hub.saved_names["1"]["names"], {"module": key})
            self.assertEqual(hub.disk, hub.saved_names)
            self.assertEqual(hub.client.modules[1].names, {"module": key, "relay_1": "Lampka"})
            self.assertFalse(hub.names_lock.locked())
        self.assertFalse(self.state["names_lock"].locked())

    async def test_complete_plan_writes_only_after_matching_admin_confirmation(self):
        pending = await self.preview(mapping={})
        self.assertFalse(pending["ready"])
        self.assertIsNone(pending["token"])
        self.assertFalse(self.state["branch_imports"])
        result = await self.preview()
        token = result["token"]
        self.assertEqual(len(token), 32)
        self.assertNotIn("DO NOT CACHE", json.dumps(result))
        self.assertNotIn("DO NOT CACHE", repr(self.state["branch_imports"]))
        self.assertFalse(self.trace)
        result["branches"][0]["name"] = "Podmieniony podgląd"
        self.project["branches"][0]["devices"][0]["name"] = "Inna nazwa"
        self.assertEqual(await self.apply(token), {"count": 6, "branches": 2})
        self.assertEqual(self.trace, ["save a", "save b", "title a", "title b", "show a", "show b"])
        for key, (entry, hub) in self.entries.items():
            self.assertEqual(entry.title, "Nowy " + key)
            self.assertEqual(hub.saved_names, hub.disk)
            self.assertEqual(hub.client.modules[1].names["module"], "Moduł " + key)
        with self.assertRaises(p.ProtocolError):
            await self.apply(token)

    async def test_no_access_by_different_user_or_connection_or_non_admin(self):
        token = (await self.preview())["token"]
        with self.assertRaises(p.ProtocolError):
            await self.apply(token, session())
        self.session.user.id = "other"
        with self.assertRaises(p.ProtocolError):
            await self.apply(token)
        self.session.user.id = "admin"
        self.session.user.is_admin = False
        for action in (self.preview(), self.apply(token)):
            with self.assertRaises(p.ProtocolError):
                await action
        self.session.user.is_admin = True
        with self.assertRaises(p.ProtocolError):
            await self.apply(token, mapping=self.mapping)
        self.assertFalse(self.trace)
        self.assertEqual((await self.apply(token))["branches"], 2)

    async def test_expiry_and_limit(self):
        first = (await self.preview())["token"]
        for _ in range(imports._LIMIT):
            token = (await self.preview())["token"]
        cache = self.state["branch_imports"]
        self.assertEqual(len(cache), imports._LIMIT)
        self.assertNotIn(first, cache)
        cache[token] = replace(cache[token], expires=0)
        with self.assertRaises(p.ProtocolError):
            await self.apply(token)
        self.assertNotIn(token, cache)
        self.assertFalse(self.trace)

    async def test_disabled_entry_also_reserves_its_title(self):
        self.configured.append(SimpleNamespace(entry_id="disabled", title=" NOWY A "))
        with self.assertRaisesRegex(p.ProtocolError, "nieaktywny"):
            await self.preview()
        self.assertFalse(self.trace)

    async def test_stale_data_rejected_before_first_save(self):
        entry, hub = self.entries["a"]
        for change in (
            lambda: setattr(entry, "title", "Zmiana"),
            lambda: entry.options.update(device="other"),
            lambda: hub.client.settings.update(device="new"),
            lambda: hub.client.modules[1].names.update(module="Nazwa"),
            lambda: setattr(hub.client.modules[1], "firmware", "41"),
            lambda: hub.saved_names["1"]["groups"].update(relay_1={"id": "k"}),
            lambda: self.configured.append(SimpleNamespace(entry_id="inactive", title="Nowy a")),
        ):
            token = (await self.preview())["token"]
            change()
            with self.assertRaises(p.ProtocolError):
                await self.apply(token)
            self.assertNotIn(token, self.state["branch_imports"])
            self.assertFalse(self.trace)

    async def test_one_token_concurrent_consumers_and_all_locks_held(self):
        token = (await self.preview())["token"]

        def locked():
            self.assertTrue(self.state["names_lock"].locked())
            self.assertTrue(all(h.names_lock.locked() for _, h in self.entries.values()))

        self.entries["a"][1].after_save = locked
        results = await asyncio.gather(self.apply(token), self.apply(token), return_exceptions=True)
        self.assertEqual(sum(isinstance(x, p.ProtocolError) for x in results), 1)
        self.assertEqual(self.trace.count("save a"), 1)
        self.assertEqual(self.trace.count("save b"), 1)

    async def test_failed_second_save_restores_both_stores_before_any_live_change(self):
        def fail():
            raise OSError("private path")

        token = (await self.preview())["token"]
        self.entries["b"][1].after_save = fail
        with self.assertRaisesRegex(p.ProtocolError, "Przywrócono"):
            await self.apply(token)
        self.assertEqual(self.trace, ["save a", "save b", "save b", "save a"])
        self.assert_restored()
        self.assertNotIn(token, self.state["branch_imports"])

    async def test_cancelled_save_restores_stores_and_propagates_cancellation(self):
        def fail():
            raise asyncio.CancelledError

        token = (await self.preview())["token"]
        self.entries["b"][1].after_save = fail
        with self.assertRaises(asyncio.CancelledError):
            await self.apply(token)
        self.assert_restored()

    async def test_failed_label_sync_restores_original_live_labels_and_titles(self):
        def fail():
            raise RuntimeError("sync failed")

        token = (await self.preview())["token"]
        self.entries["b"][1].after_show = fail
        with self.assertRaises(p.ProtocolError):
            await self.apply(token)
        self.assert_restored()

    async def test_connection_change_during_disk_write_causes_rollback(self):
        token = (await self.preview())["token"]
        self.entries["a"][1].after_save = lambda: self.entries["b"][0].options.update(device="new")
        with self.assertRaises(p.ProtocolError):
            await self.apply(token)
        self.assertEqual(self.trace, ["save a", "save a"])
        self.assert_restored()

    async def test_single_branch_legacy_does_not_change_config_entry(self):
        project = {"devices": [{"id": 1, "model": "R0806T", "name": "Kuchnia"}]}
        token = (await self.preview(project=project, mapping={"legacy": "b"}))["token"]
        self.assertEqual(await self.apply(token), {"count": 1, "branches": 1})
        self.assertEqual(self.trace, ["save b", "show b"])
        self.assertEqual(self.entries["b"][0].title, "Stary b")
