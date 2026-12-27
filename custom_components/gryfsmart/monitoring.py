"""GRYF360 pairings. Only a scoped upload key survives the short Cloud login."""

import asyncio
import json
import re
import secrets
import time
from dataclasses import dataclass

from .cloud import KEY, CloudError

MONITOR = "gryfsmart_monitoring"
PAIR_URL = "https://retusz.home.pl/gryf360/app/pair.php"
_SECRET = re.compile(r"[a-f0-9]{64}")
_ID = re.compile(r"[1-9][0-9]{0,19}")
_ERRORS = {
    400: "Nieprawidłowe dane. Pobierz ponownie podgląd projektu.",
    401: "Sesja wygasła. Zaloguj się ponownie do chmury GRYFSMART.",
    403: "Nie masz dostępu do tego projektu w chmurze.",
    404: "Serwer nie odnalazł projektu lub usługi GRYF360.",
    409: "Ten projekt ma już monitoring. Wybierz „Mam już klucz” i użyj klucza tej instalacji.",
    412: "Projekt zmienił się w chmurze. Pobierz podgląd najnowszej wersji.",
    422: "Klucz nie pasuje do tego projektu lub jest nieaktywny.",
}
_RETRY = "Nie potwierdzono połączenia. Ponów próbę z tym samym projektem."
_STORAGE = "Nie można odczytać lub zapisać ustawień GRYF360 w Home Assistant."
_MISMATCH = "Lista modułów nie zgadza się z projektem. Sprawdź wszystkie ID i modele."
_PILOT = "Działa dotychczasowy pilotaż GRYF360. Druga wysyłka jest zablokowana."


class MonitoringError(Exception):
    """Fixed messages only. Never return upstream bodies or transport errors."""


@dataclass
class Live:
    hub: object
    task: asyncio.Task | None = None
    mode: str = "waiting"
    last_sent: int | None = None
    last_scan: int | None = None
    failed: bool = False


def _validate(records):
    if not isinstance(records, dict):
        raise MonitoringError(_STORAGE)
    seen = set()
    for entry, rec in records.items():
        if (not isinstance(entry, str) or not isinstance(rec, dict)
                or rec.get("state") not in ("running", "paused", "pending")
                or not _SECRET.fullmatch(rec.get("key", ""))
                or not _ID.fullmatch(rec.get("project_id", ""))
                or rec["project_id"] in seen or not isinstance(rec.get("uuid"), str)
                or not isinstance(rec.get("name"), str) or not 1 <= len(rec["name"]) <= 100
                or not isinstance(rec.get("modules"), dict) or not 1 <= len(rec["modules"]) <= 35
                or any(not re.fullmatch(r"[1-9]|[12][0-9]|3[0-5]", mid) or not isinstance(model, str)
                       for mid, model in rec["modules"].items())):
            raise MonitoringError(_STORAGE)
        seen.add(rec["project_id"])


def _modules(prepared):
    if prepared.current_revision != prepared.revision:
        raise MonitoringError(_ERRORS[412])
    if not isinstance(prepared.cloud_id, str) or not _ID.fullmatch(prepared.cloud_id):
        raise MonitoringError(_ERRORS[400])
    modules = prepared.hub.client.modules
    expected = {str(m["id"]): m["model"] for m in prepared.labels["devices"]}
    if not expected or expected != {str(mid): m.model for mid, m in modules.items()}:
        raise MonitoringError(_MISMATCH)
    return expected


async def _pair(http, prepared, key, manual):
    body = {"action": "verify" if manual else "create", "uuid": prepared.project_id,
            "revision": prepared.revision, "project_id": prepared.cloud_id}
    headers = {"X-Gryf-Cloud": prepared.session.token, "X-Gryf-Token": key}
    try:
        async with asyncio.timeout(22), http.request(
            "POST", PAIR_URL, json=body, headers=headers, allow_redirects=False
        ) as response:
            if response.status in _ERRORS:
                raise MonitoringError(_ERRORS[response.status])
            if response.status != 200:
                raise MonitoringError(_RETRY)
            raw = bytearray()
            async for chunk in response.content.iter_chunked(2048):
                if len(raw) + len(chunk) > 2048:
                    raise MonitoringError(_RETRY)
                raw.extend(chunk)
            result = json.loads(raw)
            title = result["name"]
            if (result.get("ok") is not True or result.get("uuid") != body["uuid"]
                    or result.get("project_id") != body["project_id"]
                    or type(result.get("revision")) is not int or result["revision"] != body["revision"]
                    or not isinstance(title, str) or not 1 <= len(title) <= 100):
                raise MonitoringError(_RETRY)
            return title
    except MonitoringError:
        raise
    except Exception:
        raise MonitoringError(_RETRY) from None


class Monitoring:
    """One private store per HA. Serialize pairing across entries, never take the wire lock."""

    def __init__(self, hass, store, report, pilot=None):
        self.hass = hass
        self.store = store
        self.report = report
        self.pilot = pilot
        self.lock = asyncio.Lock()
        self.live = {}
        self.records = None

    async def load(self):
        try:
            data = await self.store.async_load()
            records = {} if data is None else data
            _validate(records)
            self.records = records
        except Exception:
            # A damaged optional monitor must never prevent local automations from starting.
            self.records = None

    def _legacy(self, entry):
        if self.pilot:
            return self.pilot in (entry, "auto")
        return "gryf360_pilot_view" in self.hass.data

    def attach(self, hub):
        entry = hub.entry.entry_id
        self.live[entry] = Live(hub)
        self._start(entry)

    def _start(self, entry):
        live = self.live.get(entry)
        rec = (self.records or {}).get(entry)
        if (live and rec and rec["state"] == "running" and not self._legacy(entry)
                and (live.task is None or live.task.done())):
            live.task = live.hub.entry.async_create_background_task(
                self.hass, self._loop(entry, live, rec), "gryf360-reports"
            )

    @staticmethod
    async def _stop(live):
        if live.task is not None:
            live.task.cancel()
            await asyncio.gather(live.task, return_exceptions=True)
            live.task = None

    async def detach(self, hub):
        entry = hub.entry.entry_id
        live = self.live.get(entry)
        if live and live.hub is hub:
            del self.live[entry]
            await self._stop(live)

    async def _loop(self, entry, live, rec):
        modules = {int(k): v for k, v in rec["modules"].items()}
        full = True
        clock = asyncio.get_running_loop().time
        while self.live.get(entry) is live and self.records.get(entry) is rec:
            if not self.hass.is_running:
                await asyncio.sleep(1)
                continue
            if self._legacy(entry):
                return
            started = clock()
            try:
                mode, sent, scanned = await self.report(
                    self.hass, live.hub, modules, rec["key"], full
                )
                live.mode, live.failed = mode, not sent
                if sent:
                    live.last_sent = int(time.time())
                    if scanned:
                        live.last_scan = live.last_sent
                full = not scanned
            except Exception:
                live.failed = True
                full = True
            await asyncio.sleep(max(1, started + 30 - clock()))

    async def _save(self, entry, record, *, reclaim=None):
        records = dict(self.records)
        if reclaim:
            records.pop(reclaim, None)
        if record is None:
            records.pop(entry, None)
        else:
            records[entry] = record
        try:
            _validate(records)
            await self.store.async_save(records)
        except Exception:
            raise MonitoringError(_STORAGE) from None
        self.records = records

    async def remove(self, entry):
        async with self.lock:
            if self.records is None:
                raise MonitoringError(_STORAGE)
            if entry in self.records:
                # This is the only copy of an automatic key. Disconnect, but allow a new
                # entry to reclaim it only through a fresh, owner-verified Cloud pairing.
                await self._park(entry)

    async def _park(self, entry):
        record = self.records[entry]
        state = "pending" if record["state"] == "pending" else "paused"
        await self._save("detached:" + record["project_id"], dict(record, state=state), reclaim=entry)

    def status(self, entry):
        live = self.live.get(entry)
        if not live:
            raise MonitoringError("Ta instalacja nie jest teraz dostępna w HA.")
        rec = (self.records or {}).get(entry, {})
        state = rec.get("state", "off")
        message = ""
        if self._legacy(entry):
            state, message = "pilot", _PILOT
        elif self.records is None:
            state, message = "error", _STORAGE
        elif state == "pending":
            message = _RETRY
        elif state == "running" and live.failed:
            state = "error"
            message = _MISMATCH if live.mode == "mismatch" else "Brak potwierdzenia wysyłki do GRYF360."
        return {"state": state, "mode": live.mode, "last_sent": live.last_sent,
                "last_scan": live.last_scan, "message": message,
                "count": len(rec.get("modules", {})), "name": rec.get("name", "")}

    async def handle(self, user, msg):
        if not user.is_admin:
            raise MonitoringError("Wymagane są uprawnienia administratora Home Assistant.")
        entry, action = msg["entry"], msg["action"]
        if action == "status":
            return self.status(entry)
        async with self.lock:
            if self.records is None:
                raise MonitoringError(_STORAGE)
            if self._legacy(entry):
                raise MonitoringError(_PILOT)
            live = self.live.get(entry)
            if not live:
                raise MonitoringError("Instalacja jest niedostępna.")
            rec = self.records.get(entry)
            if action == "enable" and (not rec or rec["state"] in ("paused", "pending")):
                await self._enable(user.id, msg, entry, live, rec)
            elif action == "pause" and rec and rec["state"] == "running":
                await self._save(entry, dict(rec, state="paused"))
                await self._stop(live)
            elif action == "resume" and rec and rec["state"] == "paused":
                await self._save(entry, dict(rec, state="running"))
                live.mode, live.failed = "waiting", False
                self._start(entry)
            else:
                raise MonitoringError("Stan monitoringu się zmienił. Odśwież panel.")
            return self.status(entry)

    async def _enable(self, owner, msg, entry, live, saved):
        cloud = self.hass.data[KEY]["cloud"]

        def current():
            item = cloud.get_prepared(owner, entry, msg.get("token"))
            if item.hub is not live.hub or self.live.get(entry) is not live or self._legacy(entry):
                raise MonitoringError("Wybierz ponownie instalację i projekt.")
            return item

        prepared = current()
        modules = _modules(prepared)
        detached = "detached:" + prepared.cloud_id
        if any(other not in (entry, detached) and old["project_id"] == prepared.cloud_id
               for other, old in self.records.items()):
            raise MonitoringError("Ten projekt jest już przypisany do innej instalacji w tym HA.")
        if saved and saved["project_id"] != prepared.cloud_id:
            if saved["state"] != "pending":
                raise MonitoringError("Wybierz dotychczasowy projekt tej instalacji.")
            await self._park(entry)
            saved = None
        saved = saved or self.records.get(detached)
        if saved and saved["uuid"] != prepared.project_id:
            raise MonitoringError(_ERRORS[403])
        verify = "key" in msg or (saved is not None and saved["state"] == "paused")
        if "key" in msg:
            key = msg["key"].strip()
            if not _SECRET.fullmatch(key):
                raise MonitoringError("Wklej cały 64-znakowy klucz GRYF360.")
        else:
            key = saved["key"] if saved else secrets.token_hex(32)
        record = {"key": key, "project_id": prepared.cloud_id, "uuid": prepared.project_id,
                  "modules": modules, "name": prepared.project["name"], "state": "pending"}
        # A lost response must not strand the only copy of a newly registered key.
        if not verify and not saved:
            await self._save(entry, record)
        try:
            current()
            title = await _pair(cloud.http, prepared, key, verify)
        except (MonitoringError, CloudError) as err:
            if not verify and (str(err) == _ERRORS[409] or (not saved and str(err) != _RETRY)):
                await self._save(entry, None, reclaim=detached)
            raise
        current()
        if _modules(prepared) != modules:
            raise MonitoringError(_MISMATCH)
        await self._save(entry, dict(record, name=title, state="running"), reclaim=detached)
        self._start(entry)
