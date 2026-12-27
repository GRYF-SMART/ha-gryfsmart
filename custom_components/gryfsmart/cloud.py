"""Bounded, owner-scoped Cloud sessions; project contents stay in the HA backend."""

import asyncio
import copy
import json
import re
import secrets
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from uuid import UUID

from .project_names import project_labels
from .protocol import ProtocolError

KEY = "gryfsmart_config_panel"
API_URL = "https://retusz.home.pl/CLOUD-GRYFEXPERT/API/index.php"
RESPONSE_LIMIT = 12_000_000
PROJECT_LIMIT = 10_000_000
SESSION_TTL = 15 * 60
PREVIEW_TTL = 10 * 60
MAX_SESSIONS = 32
MAX_PREVIEWS = 32
MAX_REVISION = 2**53 - 1

MESSAGES = {
    "cloud_login_required": "Zaloguj się do chmury GRYFSMART.",
    "cloud_session_expired": "Sesja chmury wygasła. Zaloguj się ponownie.",
    "cloud_login_failed": "Nie udało się zalogować. Sprawdź login, hasło i potwierdzenie konta.",
    "cloud_unauthorized": "Dostęp do projektów w chmurze wymaga administratora HA.",
    "cloud_invalid_request": "Nieprawidłowe dane operacji chmury.",
    "cloud_invalid_response": "Chmura zwróciła nieprawidłową odpowiedź. Spróbuj ponownie.",
    "cloud_network_error": "Nie udało się połączyć z chmurą. Sprawdź internet i spróbuj ponownie.",
    "cloud_not_found": "Projekt lub jego wersja nie jest już dostępna. Odśwież listę.",
    "cloud_conflict": "Projekt w chmurze zmienił się. Otwórz jego najnowszą wersję.",
    "cloud_revision_conflict": "W chmurze jest nowsza wersja projektu. Otwórz ją przed zapisem.",
    "cloud_idempotency_conflict": "Nie można potwierdzić tej próby zapisu. Otwórz projekt ponownie.",
    "cloud_limit": "Przekroczono limit rozmiaru lub liczby projektów. Zamknij podgląd i spróbuj ponownie.",
    "cloud_not_ready": "Integracja zmieniła się lub została wyłączona. Otwórz projekt ponownie.",
    "cloud_preview_expired": "Podgląd projektu wygasł. Wybierz projekt i wersję ponownie.",
    "cloud_names_imported": "Nazwy z tego podglądu zostały już wczytane.",
    "cloud_project_mismatch": "Projekt nie pasuje do modułów tej instalacji. Wybierz właściwą instalację.",
    "cloud_import_failed": "Nie udało się zapisać nazw w HA. Sprawdź integrację i otwórz projekt ponownie.",
}


class CloudError(ProtocolError):
    """Only fixed, non-secret messages cross the websocket boundary."""

    def __init__(self, code, status=None):
        self.code = code
        self.status = status
        super().__init__(MESSAGES[code])


@dataclass(eq=False)
class CloudSession:
    token: str = field(repr=False)
    user: dict
    deadline: float
    expires_at: str


@dataclass(eq=False)
class Prepared:
    token: str = field(repr=False)
    owner: str
    entry: str
    hub: object = field(repr=False)
    session: CloudSession = field(repr=False)
    project: dict = field(repr=False)
    labels: dict = field(repr=False)
    revision: int
    current_revision: int
    deadline: float
    generation: int
    names_imported: bool = False
    # Keep the immutable Cloud row from the authenticated metadata, never from project JSON.
    cloud_id: str | None = None

    @property
    def project_id(self):
        return _uuid(self.project.get("id"))


def _fail(code="cloud_invalid_response", status=None):
    raise CloudError(code, status)


def _text(value, maximum, minimum=0, code="cloud_invalid_response"):
    if (not isinstance(value, str) or not minimum <= len(value) <= maximum
            or any(ord(char) < 32 or ord(char) == 127 for char in value)):
        _fail(code)
    return value


def _integer(value, minimum=1, maximum=MAX_REVISION, code="cloud_invalid_response"):
    if type(value) is not int or not minimum <= value <= maximum:
        _fail(code)
    return value


def _uuid(value, code="cloud_invalid_response"):
    if not isinstance(value, str) or len(value) != 36:
        _fail(code)
    try:
        result = UUID(value)
    except ValueError:
        _fail(code)
    if not result.int or str(result) != value.lower():
        _fail(code)
    return str(result)


def _cursor(value, code="cloud_invalid_request"):
    if (not isinstance(value, str) or not re.fullmatch(r"(?:0|[1-9][0-9]{0,19})", value)
            or int(value) > 18446744073709551615):
        _fail(code)
    return value


def _object_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON key")
        result[key] = value
    return result


def _constant(_value):
    raise ValueError("Non-finite JSON value")


def _folded(value):
    if not isinstance(value, dict):
        _fail()
    result = {}
    for key, item in value.items():
        if not isinstance(key, str) or key.lower() in result:
            _fail()
        result[key.lower()] = item
    return result


def _labels_only(project):
    """A second allowlist, independent of the full snapshot retained for Cloud editing."""
    root = _folded(project)
    if not isinstance(root.get("devices"), list) or not 1 <= len(root["devices"]) <= 35:
        _fail()
    result = {"devices": []}
    if "roomgroups" in root:
        result["roomGroups"] = copy.deepcopy(root["roomgroups"])
    allowed = {
        "id", "model", "name", "inputnames", "outputnames", "regulatornames",
        "temperaturenames", "pwmname", "inputgroups", "outputgroups", "thermostatgroups",
        "pwmgroup",
    }
    for device in root["devices"]:
        folded = _folded(device)
        result["devices"].append({key: copy.deepcopy(value)
                                  for key, value in folded.items() if key in allowed})
    return result


class CloudManager:
    """No credentials are persisted; the shared HA HTTP client owns its own lifetime."""

    def __init__(self, hass, session=None, now=None):
        if session is None:
            from homeassistant.helpers.aiohttp_client import async_get_clientsession

            session = async_get_clientsession(hass)
        self.hass = hass
        self.http = session
        self.now = now or time.monotonic
        self._sessions = {}
        self._prepared = {}
        self._generation = 0
        self._lock = asyncio.Lock()

    def clear(self):
        """Synchronous unload fence, also invalidating HTTP requests already in flight."""
        self._generation += 1
        self._sessions.clear()
        self._prepared.clear()

    def discard_entry(self, entry):
        for token, prepared in tuple(self._prepared.items()):
            if prepared.entry == entry:
                self._prepared.pop(token, None)

    def _alive(self, generation=None):
        state = self.hass.data.get(KEY, {})
        if (state.get("cloud") is not self or not state.get("entries")
                or (generation is not None and generation != self._generation)):
            _fail("cloud_not_ready")

    def _drop_user(self, owner, session=None):
        if session is not None and self._sessions.get(owner) is not session:
            return
        self._sessions.pop(owner, None)
        for token, prepared in tuple(self._prepared.items()):
            if prepared.owner == owner:
                self._prepared.pop(token, None)

    def _prune(self):
        now = self.now()
        for owner, session in tuple(self._sessions.items()):
            if session.deadline <= now:
                self._drop_user(owner, session)
        for token, prepared in tuple(self._prepared.items()):
            if prepared.deadline <= now:
                self._prepared.pop(token, None)

    def session(self, owner):
        """Internal backend API; callers must retain this identity across Cloud edits."""
        self._alive()
        session = self._sessions.get(owner)
        if session is None:
            _fail("cloud_login_required")
        if session.deadline <= self.now():
            self._drop_user(owner, session)
            _fail("cloud_session_expired")
        return session

    def _check_session(self, owner, session, generation):
        self._alive(generation)
        if self.session(owner) is not session:
            _fail("cloud_session_expired")

    def _hub(self, entry):
        self._alive()
        if not isinstance(entry, str) or not 1 <= len(entry) <= 128:
            _fail("cloud_invalid_request")
        record = self.hass.data[KEY]["entries"].get(entry)
        if not record:
            _fail("cloud_not_ready")
        return record[1]

    def _status(self, owner):
        self._alive()
        self._prune()
        session = self._sessions.get(owner)
        return {"signed_in": session is not None,
                "user": dict(session.user) if session else None,
                "expires_at": session.expires_at if session else None}

    async def _send(self, method, route, *, owner=None, session=None, body=None, query=None):
        generation = self._generation
        self._alive(generation)
        if session is not None:
            self._check_session(owner, session, generation)
        # Routes are assembled by backend code only, never supplied as a websocket parameter.
        if (method not in {"GET", "POST"} or not isinstance(route, str)
                or not re.fullmatch(r"[a-zA-Z0-9/-]{1,160}", route)):
            _fail("cloud_invalid_request")
        headers = {"Accept": "application/json"}
        if session is not None:
            headers["Authorization"] = "Bearer " + session.token
        params = {**(query or {}), "route": route}
        options = {"params": params, "headers": headers, "allow_redirects": False}
        if body is not None:
            options["json"] = body
        try:
            async with asyncio.timeout(25), self.http.request(method, API_URL, **options) as response:
                if 300 <= response.status < 400:
                    _fail(status=response.status)
                if response.status == 401:
                    if session is not None:
                        self._drop_user(owner, session)
                    _fail("cloud_session_expired" if session else "cloud_login_failed", response.status)
                if response.status == 403 and session is None:
                    _fail("cloud_login_failed", response.status)
                if response.status == 404:
                    _fail("cloud_not_found", response.status)
                if response.status in (413, 429):
                    _fail("cloud_limit", response.status)
                if response.status >= 500:
                    _fail("cloud_network_error", response.status)
                if not 200 <= response.status < 300 and response.status != 409:
                    _fail("cloud_login_failed" if session is None else "cloud_invalid_response",
                          response.status)
                status = response.status
                if response.content_length is not None and response.content_length > RESPONSE_LIMIT:
                    _fail("cloud_limit")
                data = bytearray()
                async for chunk in response.content.iter_chunked(8192):
                    if len(data) + len(chunk) > RESPONSE_LIMIT:
                        _fail("cloud_limit")
                    data.extend(chunk)
                self._alive(generation)
                if session is not None:
                    self._check_session(owner, session, generation)
        except CloudError:
            raise
        except Exception:
            # Client/network exceptions may embed URLs, response content or credentials.
            raise CloudError("cloud_network_error") from None
        try:
            result = json.loads(data.decode("utf-8-sig"), object_pairs_hook=_object_pairs,
                                parse_constant=_constant)
        except (ValueError, RecursionError):
            raise CloudError("cloud_conflict" if status == 409 else "cloud_invalid_response", status) from None
        if not isinstance(result, dict):
            _fail(status=status)
        if status == 409:
            error = result.get("error")
            code = error.get("code") if isinstance(error, dict) else None
            mapped = {"revision_conflict": "cloud_revision_conflict",
                      "idempotency_conflict": "cloud_idempotency_conflict"}.get(code, "cloud_conflict")
            _fail(mapped, status)
        return result

    async def request(self, owner, method, route, body=None, query=None, *, session=None):
        """Internal editor transport, pinned to a session and the fixed HTTPS authority."""
        session = session or self.session(owner)
        return await self._send(method, route, owner=owner, session=session, body=body, query=query)

    async def _login(self, owner, message):
        login = _text(message.get("login"), 254, 1, "cloud_invalid_request").strip()
        password = message.get("password")
        if (not login or not isinstance(password, str) or not 1 <= len(password) <= 1024
                or "\x00" in password):
            _fail("cloud_invalid_request")
        self._drop_user(owner)
        self._prune()
        if len(self._sessions) >= MAX_SESSIONS:
            _fail("cloud_limit")
        generation = self._generation
        result = await self._send("POST", "auth/login", body={"login": login, "password": password})
        self._alive(generation)
        token = _text(result.get("token"), 8192, 1)
        if any(char.isspace() for char in token):
            _fail()
        user = result.get("user")
        if not isinstance(user, dict):
            _fail()
        _text(user.get("id"), 128, 1)
        identity = {key: _text(user.get(key, ""), maximum)
                    for key, maximum in (("username", 64), ("email", 254))}
        ttl = SESSION_TTL
        if "expires_at" in result:
            value = _text(result["expires_at"], 80, 1)
            try:
                expires = datetime.fromisoformat(value.replace("Z", "+00:00"))
                if expires.tzinfo is None:
                    _fail()
                ttl = min(ttl, expires.timestamp() - time.time())
            except (ValueError, OverflowError):
                raise CloudError("cloud_invalid_response") from None
        if ttl <= 0:
            _fail("cloud_session_expired")
        expires_at = datetime.fromtimestamp(time.time() + ttl, timezone.utc).isoformat()
        self._sessions[owner] = CloudSession(token, identity, self.now() + ttl, expires_at)
        return self._status(owner)

    async def _logout(self, owner):
        session = self._sessions.get(owner)
        try:
            if session and session.deadline > self.now():
                await self.request(owner, "POST", "auth/logout", body={}, session=session)
        except CloudError:
            pass
        finally:
            self._drop_user(owner, session)
        return self._status(owner)

    async def _projects(self, owner, message):
        query = {"limit": "100"}
        after = message.get("after")
        if after is not None:
            query["after_id"] = _cursor(after)
        response = await self.request(owner, "GET", "projects", query=query)
        rows = response.get("projects")
        if not isinstance(rows, list) or len(rows) > 100:
            _fail()
        result, seen = [], set()
        for row in rows:
            if not isinstance(row, dict):
                _fail()
            project = _uuid(row.get("local_uuid"))
            identity = _cursor(row.get("id"), "cloud_invalid_response")
            if project in seen or int(identity) <= int(after or "0"):
                _fail()
            seen.add(project)
            result.append({"id": identity, "local_uuid": project,
                           "name": _text(row.get("name"), 100, 1),
                           "current_revision": _integer(row.get("current_revision")),
                           "updated_at": _text(row.get("updated_at"), 80, 1)})
        cursor = response.get("next_after_id")
        if cursor is not None:
            cursor = _cursor(cursor, "cloud_invalid_response")
            if not rows or int(cursor) <= int(after or "0") or cursor != result[-1]["id"]:
                _fail()
        return {"projects": result, "next_after_id": cursor}

    async def _versions(self, owner, message):
        project = _uuid(message.get("project"), "cloud_invalid_request")
        query = {"limit": "50"}
        before = message.get("before")
        if before is not None:
            query["before_revision"] = str(_integer(before, code="cloud_invalid_request"))
        response = await self.request(owner, "GET", f"projects/{project}/versions", query=query)
        rows = response.get("versions")
        if not isinstance(rows, list) or len(rows) > 50:
            _fail()
        result, previous = [], before or MAX_REVISION + 1
        for row in rows:
            if not isinstance(row, dict):
                _fail()
            revision = _integer(row.get("revision"))
            if revision >= previous:
                _fail()
            previous = revision
            result.append({"revision": revision, "created_at": _text(row.get("created_at"), 80, 1),
                           "app_version": _text(row.get("app_version"), 64, 1)})
        cursor = response.get("next_before_revision")
        if cursor is not None:
            cursor = _integer(cursor)
            if not result or cursor != result[-1]["revision"]:
                _fail()
        return {"versions": result, "next_before_revision": cursor}

    def prepare(self, owner, entry, project, revision, current_revision=None, *, session=None,
                cloud_id=None):
        """Retain the complete backend snapshot and return only non-secret preview metadata."""
        session = session or self.session(owner)
        self._check_session(owner, session, self._generation)
        hub = self._hub(entry)
        self._prune()
        if len(self._prepared) >= MAX_PREVIEWS:
            _fail("cloud_limit")
        revision = _integer(revision)
        current_revision = _integer(current_revision if current_revision is not None else revision)
        if revision > current_revision:
            _fail()
        if not isinstance(project, dict) or type(project.get("schemaVersion")) is not int:
            _fail()
        if project["schemaVersion"] != 1:
            _fail()
        _uuid(project.get("id"))
        _text(project.get("name"), 100, 1)
        try:
            serialized = json.dumps(project, ensure_ascii=False, allow_nan=False).encode("utf-8")
        except (ValueError, TypeError, RecursionError):
            raise CloudError("cloud_invalid_response") from None
        if len(serialized) > PROJECT_LIMIT:
            _fail("cloud_limit")
        labels = _labels_only(project)
        try:
            project_labels(labels, hub.client.modules)
        except (ProtocolError, TypeError, ValueError, KeyError):
            raise CloudError("cloud_project_mismatch") from None
        token = secrets.token_urlsafe(32)
        prepared = Prepared(token, owner, entry, hub, session, copy.deepcopy(project), labels,
                            revision, current_revision, min(self.now() + PREVIEW_TTL, session.deadline),
                            self._generation, cloud_id=cloud_id)
        self._prepared[token] = prepared
        return self._summary(prepared)

    def _summary(self, prepared):
        updates = project_labels(prepared.labels, prepared.hub.client.modules)
        return {"token": prepared.token, "name": prepared.project["name"],
                "revision": prepared.revision, "current_revision": prepared.current_revision,
                "modules": [{"id": int(address), "model": record["model"],
                             "name": record["names"].get("module", "")}
                            for address, record in updates.items()],
                "names": sum(len(record["names"]) for record in updates.values()),
                "rooms": len({room["id"] for record in updates.values()
                              for room in record.get("groups", {}).values()})}

    def get_prepared(self, owner, entry, token, *, consume=False):
        self._alive()
        self._prune()
        prepared = self._prepared.get(token) if isinstance(token, str) else None
        if (prepared is None or prepared.owner != owner or prepared.entry != entry
                or prepared.generation != self._generation):
            _fail("cloud_preview_expired")
        self._check_session(owner, prepared.session, prepared.generation)
        if self._hub(entry) is not prepared.hub:
            self._prepared.pop(token, None)
            _fail("cloud_not_ready")
        if consume:
            self._prepared.pop(token)
        return prepared

    def update_prepared(self, prepared, project, revision):
        """The editor calls this only after a confirmed append to Cloud history."""
        if self.get_prepared(prepared.owner, prepared.entry, prepared.token) is not prepared:
            _fail("cloud_preview_expired")
        # Make room for the replacement while restoring the previous token on validation failure.
        self._prepared.pop(prepared.token)
        try:
            return self.prepare(prepared.owner, prepared.entry, project, revision,
                                session=prepared.session, cloud_id=prepared.cloud_id)
        except Exception:
            self._prepared[prepared.token] = prepared
            raise

    async def _preview(self, owner, message):
        project = _uuid(message.get("project"), "cloud_invalid_request")
        revision = _integer(message.get("revision"), code="cloud_invalid_request")
        entry = message.get("entry")
        hub = self._hub(entry)
        session = self.session(owner)
        generation = self._generation
        head = await self.request(owner, "GET", f"projects/{project}", session=session)
        metadata = head.get("project")
        if not isinstance(metadata, dict) or _uuid(metadata.get("local_uuid")) != project:
            _fail()
        current = _integer(metadata.get("current_revision"))
        response = await self.request(owner, "GET", f"projects/{project}/versions/{revision}",
                                      session=session)
        version, snapshot = response.get("version"), response.get("project")
        if (not isinstance(version, dict) or _integer(version.get("revision")) != revision
                or type(version.get("schema_version")) is not int or version["schema_version"] != 1
                or not isinstance(snapshot, dict) or _uuid(snapshot.get("id")) != project):
            _fail()
        self._check_session(owner, session, generation)
        if self._hub(entry) is not hub:
            _fail("cloud_not_ready")
        return self.prepare(owner, entry, snapshot, revision, current, session=session,
                            cloud_id=metadata.get("id"))

    async def _import(self, owner, message):
        prepared = self.get_prepared(owner, message.get("entry"), message.get("token"))
        if prepared.names_imported:
            _fail("cloud_names_imported")
        try:
            updates = project_labels(prepared.labels, prepared.hub.client.modules)
        except (ProtocolError, TypeError, ValueError, KeyError):
            raise CloudError("cloud_project_mismatch") from None
        # A retry cannot repeat a possibly completed HA storage write. Cloud editing stays available.
        prepared.names_imported = True
        try:
            await prepared.hub.save_names(updates)
        except Exception:
            raise CloudError("cloud_import_failed") from None
        self._check_session(owner, prepared.session, prepared.generation)
        if self._hub(prepared.entry) is not prepared.hub:
            _fail("cloud_not_ready")
        return {"count": sum(len(record["names"]) for record in updates.values())}

    async def handle(self, connection, message):
        user = getattr(connection, "user", None)
        owner = getattr(user, "id", None)
        if not getattr(user, "is_admin", False) or not isinstance(owner, str) or not owner:
            _fail("cloud_unauthorized")
        _text(owner, 128, 1, "cloud_unauthorized")
        self._alive()
        generation = self._generation
        async with self._lock:
            self._alive(generation)
            action = message.get("action")
            if action == "status":
                return self._status(owner)
            if action == "login":
                return await self._login(owner, message)
            if action == "logout":
                return await self._logout(owner)
            if action == "projects":
                return await self._projects(owner, message)
            if action == "versions":
                return await self._versions(owner, message)
            if action == "preview":
                return await self._preview(owner, message)
            if action == "import":
                return await self._import(owner, message)
            _fail("cloud_invalid_request")
