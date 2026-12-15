"""Edit one rule in an owner-bound Cloud project, with optimistic versioning."""

import asyncio
import copy
import hashlib
import json
import secrets
from dataclasses import dataclass, field
from datetime import datetime, timezone
from uuid import uuid4

from .cloud import PROJECT_LIMIT, CloudError
from .const import VERSION
from .project_rules import read_rule, replace_rule
from .protocol import ProtocolError

MAX_EDITS = 128


@dataclass(eq=False)
class Edit:
    owner: str
    entry: str
    prepared: object = field(repr=False)
    module: int
    rule: int
    fresh: bool
    lock: asyncio.Lock = field(default_factory=asyncio.Lock, repr=False)
    pending: dict | None = field(default=None, repr=False)
    fingerprint: str | None = field(default=None, repr=False)
    saved_project: dict | None = field(default=None, repr=False)
    generation: int = 0


class CloudEditor:
    def __init__(self, manager):
        self.manager = manager
        self.edits = {}
        self.completed = {}
        self.generation = 0

    def clear(self):
        self.generation += 1
        self.edits.clear()
        self.completed.clear()

    def discard_entry(self, entry):
        for token, edit in tuple(self.edits.items()):
            if edit.entry == entry:
                self.edits.pop(token, None)
        for token, saved in tuple(self.completed.items()):
            if saved["entry"] == entry:
                self.completed.pop(token, None)

    def discard_user(self, owner):
        for token, edit in tuple(self.edits.items()):
            if edit.owner == owner:
                self.edits.pop(token, None)
        for token, saved in tuple(self.completed.items()):
            if saved["owner"] == owner:
                self.completed.pop(token, None)

    def prune(self):
        for token, edit in tuple(self.edits.items()):
            if edit.prepared.deadline <= self.manager.now():
                self.edits.pop(token, None)
        for token, saved in tuple(self.completed.items()):
            if saved["deadline"] <= self.manager.now():
                self.completed.pop(token, None)

    @staticmethod
    def fingerprint(message):
        try:
            return hashlib.sha256(json.dumps(
                [message["configuration"], message.get("name", "")], sort_keys=True,
                ensure_ascii=False, allow_nan=False, separators=(",", ":"),
            ).encode()).hexdigest()
        except (KeyError, TypeError, ValueError, RecursionError):
            raise CloudError("cloud_invalid_request") from None

    def check(self, edit, prepared):
        if (edit.prepared is not prepared or edit.generation != self.generation
                or not any(value is edit for value in self.edits.values())):
            raise CloudError("cloud_preview_expired")
        self.manager.get_prepared(edit.owner, edit.entry, prepared.token)

    async def handle(self, connection, message):
        if not connection.user.is_admin:
            raise CloudError("cloud_unauthorized")
        owner = connection.user.id
        entry, token = message["entry"], message["token"]
        self.prune()
        if message["action"] == "rule_save" and message.get("edit_token") in self.completed:
            saved = self.completed[message["edit_token"]]
            if (saved["owner"], saved["entry"], saved["token"], saved["module"], saved["rule"]) != (
                owner, entry, token, message["module"], message["rule"]
            ):
                raise CloudError("cloud_preview_expired")
            if self.fingerprint(message) != saved["fingerprint"]:
                raise ProtocolError("Ten zapis został już potwierdzony. Odczytaj regułę przed nową edycją.")
            self.manager.get_prepared(owner, entry, saved["result"]["preview"]["token"])
            return copy.deepcopy(saved["result"])
        prepared = self.manager.get_prepared(owner, entry, token)
        module, number = message["module"], message["rule"]
        if type(module) is not int or type(number) is not int or not 1 <= number <= 16:
            raise CloudError("cloud_invalid_request")
        modules = prepared.hub.client.modules
        action = message["action"]
        if action in ("rule_read", "rule_new"):
            result = read_rule(prepared.project, modules, module, number,
                               new=action == "rule_new")
            if len(self.edits) >= MAX_EDITS:
                raise CloudError("cloud_limit")
            edit_token = secrets.token_urlsafe(24)
            self.edits[edit_token] = Edit(owner, entry, prepared, module, number,
                                          action == "rule_new", generation=self.generation)
            return {**result, "edit_token": edit_token}
        if action != "rule_save":
            raise CloudError("cloud_invalid_request")
        edit_token = message.get("edit_token")
        edit = self.edits.get(edit_token)
        if (edit is None or (edit.owner, edit.entry, edit.module, edit.rule)
                != (owner, entry, module, number)):
            raise CloudError("cloud_preview_expired")
        if edit.lock.locked():
            raise ProtocolError("Zapis tej reguły już trwa. Zaczekaj na wynik.")
        async with edit.lock:
            self.check(edit, prepared)
            if prepared.revision != prepared.current_revision:
                raise CloudError("cloud_revision_conflict")
            name = message.get("name", "")
            if (not isinstance(name, str) or len(name) > 100
                    or any(ord(char) < 32 or ord(char) == 127 for char in name)):
                raise ProtocolError("Nazwa reguły: maks. 100 znaków bez znaków sterujących")
            fingerprint = self.fingerprint(message)
            if edit.pending is not None and edit.fingerprint != fingerprint:
                raise ProtocolError("Najpierw ponów zapis tego samego formularza, aby ustalić wynik poprzedniej próby.")
            if edit.pending is None:
                # Build a separate immutable candidate; never mutate the loaded project.
                candidate = replace_rule(prepared.project, modules, module, number,
                                         message["configuration"], name)
                key = next((key for key in candidate if key.lower() == "savedat"), "savedAt")
                candidate[key] = datetime.now(timezone.utc).isoformat()
                if len(json.dumps(candidate, ensure_ascii=False, allow_nan=False).encode()) > PROJECT_LIMIT:
                    raise CloudError("cloud_limit")
                edit.saved_project = copy.deepcopy(candidate)
                edit.pending = {"project": candidate, "expected_revision": prepared.current_revision,
                                "request_id": str(uuid4()), "app_version": "HA-" + VERSION}
                edit.fingerprint = fingerprint
            try:
                result = await self.manager.request(
                    owner, "POST", f"projects/{prepared.project_id}/versions",
                    body=edit.pending, session=prepared.session,
                )
                version = result.get("version")
                revision = version.get("revision") if isinstance(version, dict) else None
                if type(revision) is not int or revision != prepared.current_revision + 1:
                    raise CloudError("cloud_invalid_response")
                self.check(edit, prepared)
                preview = self.manager.update_prepared(prepared, edit.saved_project, revision)
            except CloudError as error:
                # Unknown results retain the exact request_id/body for safe replay.
                if error.status is not None and 400 <= error.status < 500:
                    self.edits.pop(edit_token, None)
                    if error.code == "cloud_invalid_response":
                        raise CloudError("cloud_invalid_request", error.status) from None
                raise
            self.edits.pop(edit_token, None)
            for key, old in tuple(self.edits.items()):
                if old.prepared is prepared:
                    self.edits.pop(key, None)
            result = {"preview": preview}
            if len(self.completed) >= MAX_EDITS:
                self.completed.pop(next(iter(self.completed)))
            self.completed[edit_token] = {"owner": owner, "entry": entry, "token": token,
                                          "module": module, "rule": number,
                                          "fingerprint": fingerprint, "result": copy.deepcopy(result),
                                          "deadline": prepared.deadline}
            return result
