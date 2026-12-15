"""Cloud version writes are isolated, conflict checked and safely replayable."""

import asyncio
import copy
import importlib
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from .support import name as package_name

editor_module = importlib.import_module(package_name + ".cloud_editor")
CloudError = importlib.import_module(package_name + ".cloud").CloudError


class Manager:
    def __init__(self):
        self.project = {"id": "11111111-1111-4111-8111-111111111111", "name": "Dom",
                        "connection": {"haKey": "never-return-this-key"}, "rules": [0, 0]}
        self.prepared = SimpleNamespace(
            owner="admin", entry="home", token="preview", project_id=self.project["id"],
            project=self.project, revision=3, current_revision=3, deadline=1000,
            hub=SimpleNamespace(client=SimpleNamespace(modules={})), session=object(),
        )
        self.current = True
        self.calls = []
        self.failure = None
        self.barrier = None
        self.updated = None
        self.response = {"version": {"revision": 4}}

    def now(self):
        return 100

    def get_prepared(self, owner, entry, token):
        if self.updated is not None and (owner, entry, token) == ("admin", "home", "next-preview"):
            return self.updated
        if not self.current or (owner, entry, token) != ("admin", "home", "preview"):
            raise CloudError("cloud_preview_expired")
        return self.prepared

    async def request(self, owner, method, route, body, session):
        self.calls.append((owner, method, route, copy.deepcopy(body), session))
        if self.barrier:
            self.barrier[0].set()
            await self.barrier[1].wait()
        if self.failure:
            raise self.failure
        return self.response

    def update_prepared(self, prepared, project, revision):
        self.get_prepared(prepared.owner, prepared.entry, prepared.token)
        self.current = False
        self.project = project
        self.updated = SimpleNamespace(**{**vars(prepared), "project": project, "token": "next-preview"})
        return {"token": "next-preview", "name": "Dom", "revision": revision}


def read_rule(project, modules, module, number, *, new=False):
    return {"configuration": {"enabled": 0, "events": [0]}, "name": "Nowa" if new else "Stara"}


def replace_rule(project, modules, module, number, configuration, name):
    result = copy.deepcopy(project)
    result["rules"][number - 1] = {"name": name, **configuration}
    return result


class CloudEditorTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.manager = Manager()
        self.editor = editor_module.CloudEditor(self.manager)
        self.admin = SimpleNamespace(user=SimpleNamespace(id="admin", is_admin=True))
        self.message = {"entry": "home", "module": 2, "rule": 1, "token": "preview"}
        for symbol, value in [("read_rule", read_rule), ("replace_rule", replace_rule)]:
            patcher = patch.object(editor_module, symbol, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    async def draft(self, action="rule_read"):
        response = await self.editor.handle(self.admin, dict(self.message, action=action))
        return dict(self.message, action="rule_save", edit_token=response["edit_token"],
                    name="Lampa", configuration={"enabled": 1, "events": [1]})

    async def test_read_new_and_save_never_touch_hardware_or_expose_project(self):
        before = copy.deepcopy(self.manager.project)
        response = await self.editor.handle(self.admin, dict(self.message, action="rule_new"))
        self.assertEqual(response["name"], "Nowa")
        self.assertNotIn("never-return-this-key", str(response))
        self.assertEqual(self.manager.calls, [])
        request = await self.draft()
        result = await self.editor.handle(self.admin, request)
        self.assertEqual(result["preview"]["revision"], 4)
        call = self.manager.calls[0]
        self.assertEqual(call[:3], ("admin", "POST", f"projects/{before['id']}/versions"))
        self.assertEqual(call[3]["expected_revision"], 3)
        self.assertEqual(call[3]["app_version"], "HA-0.3.19")
        self.assertEqual(call[3]["project"]["connection"], before["connection"])
        self.assertEqual(call[3]["project"]["rules"][1], before["rules"][1])
        self.assertEqual(before, self.manager.prepared.project)
        self.assertNotIn("never-return-this-key", str(result))

    async def test_unknown_result_replays_same_request_and_rejects_changed_draft(self):
        request = await self.draft()
        self.manager.failure = CloudError("cloud_network_error")
        with self.assertRaises(CloudError):
            await self.editor.handle(self.admin, request)
        changed = dict(request, name="Inny formularz")
        with self.assertRaisesRegex(editor_module.ProtocolError, "ten sam|tego samego"):
            await self.editor.handle(self.admin, changed)
        self.assertEqual(len(self.manager.calls), 1)
        self.manager.failure = None
        await self.editor.handle(self.admin, request)
        self.assertEqual(self.manager.calls[0][3], self.manager.calls[1][3])

    async def test_lost_websocket_success_is_acknowledged_without_another_upload(self):
        request = await self.draft()
        first = await self.editor.handle(self.admin, request)
        replay = await self.editor.handle(self.admin, copy.deepcopy(request))
        self.assertEqual(first, replay)
        self.assertEqual(len(self.manager.calls), 1)
        with self.assertRaises(editor_module.ProtocolError):
            await self.editor.handle(self.admin, dict(request, name="Inna reguła"))
        self.editor.discard_user("admin")
        with self.assertRaises(CloudError):
            await self.editor.handle(self.admin, request)

    async def test_malformed_success_keeps_the_same_pending_upload(self):
        request = await self.draft()
        self.manager.response = {"version": ["unexpected"]}
        with self.assertRaises(CloudError) as error:
            await self.editor.handle(self.admin, request)
        self.assertEqual(error.exception.code, "cloud_invalid_response")
        self.manager.response = {"version": {"revision": 4}}
        await self.editor.handle(self.admin, request)
        self.assertEqual(self.manager.calls[0][3], self.manager.calls[1][3])

    async def test_conflict_old_revision_and_guest_are_read_only(self):
        request = await self.draft()
        self.manager.prepared.current_revision = 4
        with self.assertRaises(CloudError) as error:
            await self.editor.handle(self.admin, request)
        self.assertEqual(error.exception.code, "cloud_revision_conflict")
        self.assertEqual(self.manager.calls, [])
        self.manager.prepared.current_revision = 3
        self.manager.failure = CloudError("cloud_revision_conflict", 409)
        with self.assertRaises(CloudError):
            await self.editor.handle(self.admin, request)
        self.assertNotIn(request["edit_token"], self.editor.edits)
        guest = SimpleNamespace(user=SimpleNamespace(id="guest", is_admin=False))
        with self.assertRaises(CloudError):
            await self.editor.handle(guest, dict(self.message, action="rule_read"))
        other = SimpleNamespace(user=SimpleNamespace(id="other-admin", is_admin=True))
        with self.assertRaises(CloudError):
            await self.editor.handle(other, request)
        self.assertEqual(len(self.manager.calls), 1)

    async def test_parallel_save_and_unload_do_not_restore_old_editor(self):
        request = await self.draft()
        entered, release = asyncio.Event(), asyncio.Event()
        self.manager.barrier = entered, release
        running = asyncio.create_task(self.editor.handle(self.admin, request))
        await entered.wait()
        with self.assertRaisesRegex(editor_module.ProtocolError, "już trwa"):
            await self.editor.handle(self.admin, request)
        self.editor.clear()
        release.set()
        with self.assertRaises(CloudError):
            await running
        self.assertEqual(self.editor.edits, {})
        self.assertTrue(self.manager.current)

    async def test_target_change_logout_and_expired_draft_are_rejected(self):
        request = await self.draft()
        for field, value in [("entry", "other"), ("module", 3), ("rule", 2)]:
            with self.assertRaises(CloudError):
                await self.editor.handle(self.admin, dict(request, **{field: value}))
        self.editor.discard_user("admin")
        with self.assertRaises(CloudError):
            await self.editor.handle(self.admin, request)
        self.assertEqual(self.manager.calls, [])
