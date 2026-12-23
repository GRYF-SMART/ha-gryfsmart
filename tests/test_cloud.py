"""Cloud API contracts, ownership, bounded reads and no-hardware project previews."""

import asyncio
import copy
import importlib
import json
import time
import unittest
from collections import deque
from types import SimpleNamespace
from unittest.mock import patch

from .support import name, protocol

cloud = importlib.import_module(name + ".cloud")
PROJECT_ID = "8d98e05c-b3ce-450b-90d1-ba2664d3c77e"
OTHER_ID = "92c42d52-6c47-4418-a39e-a34269ef70fb"
TOKEN = "cloud-session-test-secret"
PASSWORD = "untrimmed password secret "


class Response:
    def __init__(self, value=None, *, status=200, raw=None, length="auto", gate=None):
        self.data = raw if raw is not None else json.dumps(value, ensure_ascii=False).encode()
        self.status = status
        self.content_length = len(self.data) if length == "auto" else length
        self.content = self
        self.gate = gate
        self.started = asyncio.Event()
        self.chunks = 0

    async def __aenter__(self):
        self.started.set()
        if self.gate is not None:
            await self.gate.wait()
        return self

    async def __aexit__(self, *args):
        return False

    async def iter_chunked(self, size):
        for offset in range(0, len(self.data), size):
            self.chunks += 1
            yield self.data[offset:offset + size]


class HTTP:
    def __init__(self):
        self.responses = deque()
        self.calls = []

    def add(self, value=None, **options):
        response = Response(value, **options)
        self.responses.append(response)
        return response

    def request(self, method, url, **options):
        self.calls.append((method, url, copy.deepcopy(options)))
        response = self.responses.popleft()
        if isinstance(response, Exception):
            raise response
        return response


class Hub:
    def __init__(self):
        self.client = SimpleNamespace(modules={1: protocol.Module(1, "R0806T", "40")})
        self.saved = []

    async def save_names(self, updates):
        self.saved.append(copy.deepcopy(updates))


def project():
    return {
        "id": PROJECT_ID, "schemaVersion": 1, "name": "Dom i ogród",
        "savedAt": "2026-12-15T12:00:00Z",
        "connection": {"mode": "HA", "haKey": "private-hardware-pairing-key"},
        "devices": [{"id": 1, "model": "R0806T", "name": "Rozdzielnia",
                     "outputNames": ["Oświetlenie ogrodu i tarasu", "Salon", "Kuchnia", "", "", ""],
                     "configuration": {"rules": [{"enabled": True, "actions": [2] * 6}]},
                     "outputGroups": {"1": "salon"}}],
        "roomGroups": [{"id": "salon", "name": "Salon", "icon": "🏠"}],
    }


class CloudTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.http = HTTP()
        self.now = 100.0
        self.hub = Hub()
        self.hass = SimpleNamespace(data={cloud.KEY: {"entries": {
            "installation": (SimpleNamespace(title="Dom"), self.hub)}}})
        self.manager = cloud.CloudManager(self.hass, self.http, lambda: self.now)
        self.hass.data[cloud.KEY]["cloud"] = self.manager
        self.admin = SimpleNamespace(user=SimpleNamespace(id="admin", is_admin=True))
        self.other = SimpleNamespace(user=SimpleNamespace(id="other-admin", is_admin=True))

    async def action(self, action, actor=None, **fields):
        return await self.manager.handle(actor or self.admin, {"action": action, **fields})

    async def login(self, actor=None, *, expiry=None):
        result = {"token": TOKEN, "user": {"id": "7", "username": "tester",
                                          "email": "tester@example.invalid"}}
        if expiry is not None:
            result["expires_at"] = expiry
        self.http.add(result)
        return await self.action("login", actor, login="  tester  ", password=PASSWORD)

    def add_preview(self, snapshot=None, revision=3, current=3, **options):
        self.http.add({"project": {"local_uuid": PROJECT_ID, "current_revision": current}})
        return self.http.add({"project": snapshot if snapshot is not None else project(),
                              "version": {"revision": revision, "schema_version": 1}}, **options)

    async def preview(self, **fields):
        return await self.action("preview", project=PROJECT_ID, revision=3,
                                 entry="installation", **fields)

    async def test_login_transport_and_status_never_expose_credentials(self):
        status = await self.login()
        method, url, options = self.http.calls[0]
        self.assertEqual((method, url), ("POST", cloud.API_URL))
        self.assertEqual(options["params"], {"route": "auth/login"})
        self.assertEqual(options["json"], {"login": "tester", "password": PASSWORD})
        self.assertNotIn("Authorization", options["headers"])
        self.assertFalse(options["allow_redirects"])
        self.assertTrue(status["signed_in"])
        self.assertEqual(status["user"], {"username": "tester", "email": "tester@example.invalid"})
        self.assertNotIn(TOKEN, json.dumps(status))
        self.assertNotIn(PASSWORD, repr(self.manager.__dict__))
        self.assertNotIn(TOKEN, repr(self.manager._sessions))
        self.assertEqual(await self.action("status", self.other),
                         {"signed_in": False, "user": None, "expires_at": None})
        self.http.add({"projects": [], "next_after_id": None})
        await self.action("projects")
        self.assertEqual(self.http.calls[-1][2]["headers"]["Authorization"], "Bearer " + TOKEN)

    async def test_project_and_version_pages_use_database_cursor_and_uuid(self):
        await self.login()
        self.http.add({"projects": [{"id": "12", "local_uuid": PROJECT_ID, "name": "Dom",
                                    "current_revision": 8, "updated_at": "2026-12-15T12:00:00Z",
                                    "secret": TOKEN}], "next_after_id": "12"})
        page = await self.action("projects", after="7")
        self.assertEqual(page["projects"][0]["local_uuid"], PROJECT_ID)
        self.assertNotIn("secret", page["projects"][0])
        self.assertEqual(self.http.calls[-1][2]["params"],
                         {"route": "projects", "limit": "100", "after_id": "7"})
        self.http.add({"versions": [{"revision": 6, "app_version": "0.5.94",
                                    "created_at": "2026-12-15T12:00:00Z", "request_id": TOKEN}],
                       "next_before_revision": 6})
        page = await self.action("versions", project=PROJECT_ID, before=8)
        self.assertEqual(page["versions"][0]["revision"], 6)
        self.assertNotIn("request_id", page["versions"][0])
        self.assertEqual(self.http.calls[-1][2]["params"],
                         {"route": f"projects/{PROJECT_ID}/versions", "limit": "50",
                          "before_revision": "8"})
        self.http.add({"versions": [], "next_before_revision": None})
        self.assertIsNone((await self.action("versions", project=PROJECT_ID))["next_before_revision"])

    async def test_preview_keeps_full_backend_snapshot_but_returns_only_metadata(self):
        await self.login()
        snapshot = project()
        self.add_preview(snapshot, current=4)
        result = await self.preview()
        self.assertEqual(result["revision"], 3)
        self.assertEqual(result["current_revision"], 4)
        self.assertEqual(result["names"], 7)
        self.assertEqual(result["rooms"], 1)
        self.assertEqual(result["modules"], [{"id": 1, "model": "R0806T", "name": "Rozdzielnia"}])
        self.assertNotIn("pairing-key", json.dumps(result))
        self.assertNotIn("configuration", json.dumps(result))
        prepared = self.manager.get_prepared("admin", "installation", result["token"])
        self.assertEqual(prepared.project, snapshot)
        self.assertNotIn("connection", prepared.labels)
        self.assertNotIn("configuration", prepared.labels["devices"][0])
        snapshot["connection"]["haKey"] = "changed-after-download"
        self.assertNotEqual(prepared.project, snapshot)
        self.assertEqual(self.hub.saved, [], "Selecting a project cannot change HA or hardware")

    async def test_import_only_names_once_and_retains_cloud_editor_snapshot(self):
        await self.login()
        self.add_preview()
        preview = await self.preview()
        result = await self.action("import", entry="installation", token=preview["token"])
        self.assertEqual(result, {"count": 7})
        self.assertEqual(len(self.hub.saved), 1)
        saved = self.hub.saved[0]
        self.assertEqual(saved["1"]["names"]["relay_1"], "Oświetlenie ogrodu i tarasu")
        self.assertEqual(set(saved["1"]), {"model", "names", "groups"})
        self.assertEqual(saved["1"]["groups"]["relay_1"]["id"], "salon")
        with self.assertRaises(cloud.CloudError) as caught:
            await self.action("import", entry="installation", token=preview["token"])
        self.assertEqual(caught.exception.code, "cloud_names_imported")
        prepared = self.manager.get_prepared("admin", "installation", preview["token"])
        self.assertTrue(prepared.names_imported)
        self.assertEqual(prepared.project["devices"][0]["configuration"]["rules"][0]["enabled"], True)
        self.assertEqual([method for method, _, _ in self.http.calls], ["POST", "GET", "GET"])

    async def test_other_admin_cannot_import_inspect_or_log_out_another_session(self):
        await self.login()
        self.add_preview()
        preview = await self.preview()
        with self.assertRaises(cloud.CloudError):
            self.manager.get_prepared("other-admin", "installation", preview["token"])
        with self.assertRaises(cloud.CloudError):
            await self.action("import", self.other, entry="installation", token=preview["token"])
        await self.action("logout", self.other)
        self.assertTrue((await self.action("status"))["signed_in"])
        self.assertEqual(self.hub.saved, [])
        self.assertEqual(len(self.http.calls), 3)

    async def test_guest_and_bad_requests_never_contact_cloud(self):
        guest = SimpleNamespace(user=SimpleNamespace(id="guest", is_admin=False))
        with self.assertRaises(cloud.CloudError) as caught:
            await self.action("login", guest, login="test", password="password")
        self.assertEqual(caught.exception.code, "cloud_unauthorized")
        for request in [{"action": "other"}, {"action": "versions", "project": "https://evil.invalid"},
                        {"action": "projects", "after": "1&route=auth/logout"},
                        {"action": "preview", "project": PROJECT_ID, "revision": True,
                         "entry": "installation"}]:
            with self.subTest(request=request), self.assertRaises(cloud.CloudError):
                await self.manager.handle(self.admin, request)
        self.assertEqual(self.http.calls, [])

    async def test_expiry_caps_memory_and_invalidates_previews(self):
        await self.login()
        self.add_preview()
        preview = await self.preview()
        self.now += cloud.PREVIEW_TTL + 1
        with self.assertRaises(cloud.CloudError):
            self.manager.get_prepared("admin", "installation", preview["token"])
        self.assertTrue((await self.action("status"))["signed_in"])
        self.now += cloud.SESSION_TTL
        self.assertFalse((await self.action("status"))["signed_in"])
        self.assertEqual(self.manager._prepared, {})
        with patch.object(cloud, "MAX_SESSIONS", 1):
            await self.login()
            with self.assertRaises(cloud.CloudError) as caught:
                await self.action("login", self.other, login="other", password="password")
            self.assertEqual(caught.exception.code, "cloud_limit")
        with patch.object(cloud, "MAX_PREVIEWS", 1):
            first = self.manager.prepare("admin", "installation", project(), 1)
            with self.assertRaises(cloud.CloudError):
                self.manager.prepare("admin", "installation", project(), 1)
            prepared = self.manager.get_prepared("admin", "installation", first["token"])
            replaced = self.manager.update_prepared(prepared, project(), 2)
            self.assertNotEqual(replaced["token"], first["token"])
            self.assertEqual(len(self.manager._prepared), 1)

    async def test_server_expiry_is_respected_and_expired_login_is_not_retained(self):
        expires = cloud.datetime.fromtimestamp(int(time.time()) + 30, cloud.timezone.utc).isoformat()
        await self.login(expiry=expires)
        self.assertLessEqual(self.manager.session("admin").deadline, self.now + 30)
        self.now += 31
        self.assertFalse((await self.action("status"))["signed_in"])
        with self.assertRaises(cloud.CloudError):
            await self.login(expiry="2020-01-01T00:00:00Z")
        self.assertFalse((await self.action("status"))["signed_in"])

    async def test_401_clears_only_affected_owner_and_logout_clears_on_network_failure(self):
        await self.login()
        await self.login(self.other)
        self.http.add(status=401, raw=b"password raw service secret")
        with self.assertRaises(cloud.CloudError) as caught:
            await self.action("projects")
        self.assertEqual(caught.exception.code, "cloud_session_expired")
        self.assertEqual(caught.exception.status, 401)
        self.assertFalse((await self.action("status"))["signed_in"])
        self.assertTrue((await self.action("status", self.other))["signed_in"])
        self.http.responses.append(OSError(TOKEN + PASSWORD))
        self.assertFalse((await self.action("logout", self.other))["signed_in"])
        self.assertEqual(self.http.calls[-1][2]["params"]["route"], "auth/logout")

    async def test_unload_during_login_cannot_restore_a_session(self):
        gate = asyncio.Event()
        response = self.http.add({"token": TOKEN, "user": {"id": "7"}}, gate=gate)
        pending = asyncio.create_task(self.action("login", login="tester", password=PASSWORD))
        await response.started.wait()
        self.manager.clear()
        gate.set()
        with self.assertRaises(cloud.CloudError) as caught:
            await pending
        self.assertEqual(caught.exception.code, "cloud_not_ready")
        self.assertEqual(self.manager._sessions, {})

    async def test_unload_or_replacement_during_download_cannot_create_preview(self):
        for unload in (True, False):
            with self.subTest(unload=unload):
                await self.login()
                gate = asyncio.Event()
                response = self.add_preview(gate=gate)
                pending = asyncio.create_task(self.preview())
                await response.started.wait()
                if unload:
                    self.manager.clear()
                else:
                    self.hass.data[cloud.KEY]["entries"]["installation"] = (None, Hub())
                gate.set()
                with self.assertRaises(cloud.CloudError):
                    await pending
                self.assertEqual(self.manager._prepared, {})
                self.assertEqual(self.hub.saved, [])
                self.hass.data[cloud.KEY]["entries"]["installation"] = (None, self.hub)

    async def test_hub_replacement_and_account_change_invalidate_existing_preview(self):
        await self.login()
        preview = self.manager.prepare("admin", "installation", project(), 3)
        prepared = self.manager.get_prepared("admin", "installation", preview["token"])
        self.hass.data[cloud.KEY]["entries"]["installation"] = (None, Hub())
        with self.assertRaises(cloud.CloudError):
            self.manager.get_prepared("admin", "installation", preview["token"])
        self.hass.data[cloud.KEY]["entries"]["installation"] = (None, self.hub)
        preview = self.manager.prepare("admin", "installation", project(), 3)
        await self.login()
        with self.assertRaises(cloud.CloudError):
            self.manager.get_prepared("admin", "installation", preview["token"])
        with self.assertRaises(cloud.CloudError):
            await self.manager.request("admin", "POST", f"projects/{PROJECT_ID}/versions",
                                       body={}, session=prepared.session)

    async def test_exact_project_revision_and_schema_are_checked_before_retention(self):
        await self.login()
        for wrong in ("id", "revision", "schema", "model", "count"):
            snapshot = project()
            version = {"revision": 3, "schema_version": 1}
            if wrong == "id":
                snapshot["id"] = OTHER_ID
            if wrong == "revision":
                version["revision"] = 2
            if wrong == "schema":
                snapshot["schemaVersion"] = 2
            if wrong == "model":
                snapshot["devices"][0]["model"] = "R0808"
            if wrong == "count":
                snapshot["devices"][0]["outputNames"] = ["not six channels"]
            self.http.add({"project": {"local_uuid": PROJECT_ID, "current_revision": 3}})
            self.http.add({"project": snapshot, "version": version})
            with self.subTest(wrong=wrong), self.assertRaises(cloud.CloudError):
                await self.preview()
            self.assertEqual(self.manager._prepared, {})
        self.assertEqual(self.hub.saved, [])

    async def test_bad_json_redirects_timeout_and_http_conflicts_are_safe(self):
        await self.login()
        for raw in (b"{", b"[]", b'{"projects":[],"projects":[]}', b'{"x":NaN}'):
            self.http.add(raw=raw)
            with self.assertRaises(cloud.CloudError) as caught:
                await self.action("projects")
            self.assertEqual(caught.exception.code, "cloud_invalid_response")
        self.http.add(status=302, raw=b"redirect-token=" + TOKEN.encode())
        with self.assertRaises(cloud.CloudError) as caught:
            await self.action("projects")
        self.assertEqual(caught.exception.status, 302)
        self.assertFalse(self.http.calls[-1][2]["allow_redirects"])
        for error in (TimeoutError(PASSWORD), OSError(TOKEN)):
            self.http.responses.append(error)
            with self.assertRaises(cloud.CloudError) as caught:
                await self.action("projects")
            self.assertEqual(caught.exception.code, "cloud_network_error")
            self.assertNotIn(PASSWORD, str(caught.exception))
            self.assertNotIn(TOKEN, str(caught.exception))
        for code in ("revision_conflict", "idempotency_conflict"):
            self.http.add({"error": {"code": code, "message": TOKEN}}, status=409)
            with self.assertRaises(cloud.CloudError) as caught:
                await self.manager.request("admin", "POST", f"projects/{PROJECT_ID}/versions", {})
            self.assertEqual(caught.exception.status, 409)
            self.assertEqual(caught.exception.code, "cloud_" + code)
            self.assertNotIn(TOKEN, str(caught.exception))

    async def test_response_and_project_limits_cover_chunked_bodies(self):
        await self.login()
        for content_length in (None, 1000000):
            response = self.http.add(raw=b" " * 100, length=content_length)
            with patch.object(cloud, "RESPONSE_LIMIT", 64), self.assertRaises(cloud.CloudError) as caught:
                await self.action("projects")
            self.assertEqual(caught.exception.code, "cloud_limit")
            self.assertEqual(response.chunks, 1 if content_length is None else 0)
        with patch.object(cloud, "PROJECT_LIMIT", 128), self.assertRaises(cloud.CloudError) as caught:
            self.manager.prepare("admin", "installation", project(), 1)
        self.assertEqual(caught.exception.code, "cloud_limit")
        self.assertEqual(self.manager._prepared, {})

    async def test_bad_pagination_is_rejected_without_repeated_requests(self):
        await self.login()
        bad_projects = {"projects": [{"id": "9", "local_uuid": PROJECT_ID, "name": "Dom",
                                       "current_revision": 3, "updated_at": "now"}],
                        "next_after_id": "8"}
        self.http.add(bad_projects)
        with self.assertRaises(cloud.CloudError):
            await self.action("projects", after="8")
        for revisions in ([3, 3], [3, 4], [True]):
            self.http.add({"versions": [{"revision": n, "created_at": "now", "app_version": "test"}
                                        for n in revisions], "next_before_revision": None})
            with self.assertRaises(cloud.CloudError):
                await self.action("versions", project=PROJECT_ID)
        self.assertEqual(len(self.http.calls), 5)

    async def test_import_revalidates_module_identity_and_parallel_retries_write_once(self):
        await self.login()
        preview = self.manager.prepare("admin", "installation", project(), 1)
        self.hub.client.modules[1] = protocol.Module(1, "R0808", "40")
        with self.assertRaises(cloud.CloudError):
            await self.action("import", entry="installation", token=preview["token"])
        self.assertEqual(self.hub.saved, [])
        self.hub.client.modules[1] = protocol.Module(1, "R0806T", "40")
        outcomes = await asyncio.gather(
            self.action("import", entry="installation", token=preview["token"]),
            self.action("import", entry="installation", token=preview["token"]),
            return_exceptions=True,
        )
        self.assertEqual(sum(isinstance(item, dict) for item in outcomes), 1)
        self.assertEqual(len(self.hub.saved), 1)
        self.manager.discard_entry("installation")
        self.assertEqual(self.manager._prepared, {})

    async def test_editor_snapshot_rotation_preserves_private_fields_and_resets_names(self):
        await self.login()
        preview = self.manager.prepare("admin", "installation", project(), 3)
        prepared = self.manager.get_prepared("admin", "installation", preview["token"])
        prepared.names_imported = True
        updated = copy.deepcopy(prepared.project)
        updated["devices"][0]["configuration"]["rules"][0]["enabled"] = False
        next_preview = self.manager.update_prepared(prepared, updated, 4)
        with self.assertRaises(cloud.CloudError):
            self.manager.get_prepared("admin", "installation", preview["token"])
        after = self.manager.get_prepared("admin", "installation", next_preview["token"])
        self.assertFalse(after.names_imported)
        self.assertEqual(after.revision, 4)
        self.assertEqual(after.current_revision, 4)
        self.assertEqual(after.project["connection"], project()["connection"])
        self.assertNotIn("private-hardware-pairing-key", json.dumps(next_preview))
        self.assertEqual(self.hub.saved, [])

    async def test_editor_replays_success_when_websocket_ack_was_lost(self):
        from .test_project_rules import project_rule

        editor_module = importlib.import_module(name + ".cloud_editor")
        await self.login()
        snapshot = project()
        snapshot["devices"][0]["configuration"]["rules"] = [
            project_rule(self.hub.client.modules[1]) for _ in range(16)
        ]
        preview = self.manager.prepare("admin", "installation", snapshot, 3)
        editor = editor_module.CloudEditor(self.manager)
        context = {"entry": "installation", "token": preview["token"], "module": 1, "rule": 2}
        draft = await editor.handle(self.admin, {**context, "action": "rule_read"})
        configuration = draft["configuration"]
        configuration["enabled"] = 1
        configuration["events"][0] = 4
        configuration["actions"][0] = 1
        request = {**context, "action": "rule_save", "edit_token": draft["edit_token"],
                   "name": "Reguła z HA", "configuration": configuration}
        self.http.add({"project": {"local_uuid": PROJECT_ID, "current_revision": 4},
                       "version": {"revision": 4}})
        confirmed = await editor.handle(self.admin, request)
        # HA completed the write, but the browser never received this result.
        # An identical websocket retry must confirm success without another POST.
        replayed = await editor.handle(self.admin, copy.deepcopy(request))
        self.assertEqual(replayed, confirmed)
        writes = [call for call in self.http.calls
                  if call[0] == "POST" and call[2]["params"]["route"].endswith("/versions")]
        self.assertEqual(len(writes), 1)
        self.assertNotIn("private-hardware-pairing-key", json.dumps(replayed))
        self.assertEqual(self.hub.saved, [])
