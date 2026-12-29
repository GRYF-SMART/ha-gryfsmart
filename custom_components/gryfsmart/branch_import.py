"""Short-lived, admin-confirmed, label-only imports into existing HA entries."""

import asyncio
import copy
import hashlib
import json
import secrets
import time
import unicodedata
from contextlib import AsyncExitStack
from dataclasses import dataclass

from .const import DOMAIN
from .project_branches import ImportPlan, plan_import
from .protocol import ProtocolError

_TTL = 300
_LIMIT = 8
_STALE = "Zmieniły się połączenia, moduły lub nazwy w HA. Przygotuj podgląd ponownie."


@dataclass(frozen=True)
class _Preview:
    user: str
    session: int
    expires: float
    plan: ImportPlan
    signature: bytes
    timer: asyncio.TimerHandle


def _signature(hass, entries):
    """Fingerprint the route and label baseline, without retaining connection settings."""
    records = []
    for key, (entry, hub) in sorted(entries.items()):
        client = hub.client
        modules = [(n, m.id, m.model, m.firmware, m.position, m.names)
                   for n, m in sorted(client.modules.items())]
        records.append((key, id(entry), id(hub), id(client), entry.title, dict(entry.data),
                        dict(entry.options), getattr(client, "settings", None),
                        getattr(client, "gateway_mac", None), modules, hub.saved_names))
    titles = sorted((e.entry_id, e.title) for e in hass.config_entries.async_entries(DOMAIN))
    baseline = json.dumps([records, titles], sort_keys=True, default=str)
    return hashlib.sha256(baseline.encode()).digest()


def _preview(hass, state, connection, message, cache):
    entries = state["entries"]
    plan = plan_import(message["project"], entries, message.get("mapping"))
    if not plan.preview["ready"]:
        return plan.preview | {"token": None}
    # The panel lists loaded entries only, but a disabled entry still owns its title.
    reserved = {unicodedata.normalize("NFC", e.title.strip()).casefold()
                for e in hass.config_entries.async_entries(DOMAIN) if e.entry_id not in entries}
    for row in plan.preview["branches"]:
        if row["entry"] in plan.titles and row["name"].casefold() in reserved:
            raise ProtocolError(f"Nazwa „{row['name']}” jest już zajęta przez nieaktywny wpis HA.")
    signature = _signature(hass, entries)
    while len(cache) >= _LIMIT:
        cache.pop(next(iter(cache))).timer.cancel()
    token = secrets.token_urlsafe(24)
    timer = asyncio.get_running_loop().call_later(_TTL, cache.pop, token, None)
    cache[token] = _Preview(connection.user.id, id(connection), time.monotonic() + _TTL,
                            plan, signature, timer)
    return copy.deepcopy(plan.preview) | {"token": token}


def _take(cache, connection, message):
    if set(message) - {"id", "type", "action", "token"}:
        raise ProtocolError("Zatwierdzenie wymaga wyłącznie tokenu podglądu.")
    token = message.get("token")
    item = cache.get(token) if isinstance(token, str) else None
    if item is None or item.user != connection.user.id or item.session != id(connection):
        raise ProtocolError("Nieaktywny podgląd importu. Przygotuj go ponownie.")
    del cache[token]
    item.timer.cancel()
    if time.monotonic() >= item.expires:
        raise ProtocolError("Podgląd importu wygasł. Przygotuj go ponownie.")
    return item


async def _commit(hass, state, item):
    plan = item.plan

    def check_baseline():
        if _signature(hass, state["entries"]) != item.signature:
            raise ProtocolError(_STALE)

    check_baseline()
    selected = {key: state["entries"][key] for key in sorted(plan.updates)}
    merged = {key: hub.merged_names(plan.updates[key]) for key, (_, hub) in selected.items()}
    originals = {key: (entry.title, copy.deepcopy(hub.saved_names),
                       {n: dict(m.names) for n, m in hub.client.modules.items()})
                 for key, (entry, hub) in selected.items()}
    attempted, renamed, shown = [], [], []
    try:
        # Keep the live registry unchanged until all stores have accepted the update.
        for key, (_, hub) in selected.items():
            attempted.append(key)  # A failing save may already have reached the disk.
            await hub.name_store.async_save(merged[key])
            check_baseline()  # Unloads and changes in HA can occur during disk I/O.
        for key, (entry, _) in selected.items():
            if key in plan.titles and entry.title != plan.titles[key]:
                renamed.append(key)
                hass.config_entries.async_update_entry(entry, title=plan.titles[key])
                if entry.title != plan.titles[key]:
                    raise ProtocolError("Nie udało się zmienić nazwy wpisu HA.")
        for key, (_, hub) in selected.items():
            shown.append(key)
            hub.show_names(merged[key])
    except (Exception, asyncio.CancelledError) as error:
        failed = False
        for key in reversed(renamed):
            entry = selected[key][0]
            try:
                if entry.title != originals[key][0]:
                    hass.config_entries.async_update_entry(entry, title=originals[key][0])
                    failed |= entry.title != originals[key][0]
            except Exception:
                failed = True
        for key in reversed(shown):
            hub = selected[key][1]
            try:
                # show_names merges overrides. Remove any newly introduced labels first.
                for address, names in originals[key][2].items():
                    module = hub.client.modules[address]
                    module.names.clear()
                    module.names.update(names)
                hub.show_names(originals[key][1])
            except Exception:
                failed = True
        for key in reversed(attempted):
            try:
                await selected[key][1].name_store.async_save(originals[key][1])
            except Exception:
                failed = True
        if isinstance(error, asyncio.CancelledError):
            raise
        if failed:
            raise ProtocolError("Import przerwany. Nie udało się przywrócić wszystkich nazw. "
                                "Sprawdź wpisy i pamięć HA.") from None
        if isinstance(error, ProtocolError):
            raise
        raise ProtocolError("Import przerwany. Przywrócono poprzednie nazwy w HA.") from None
    return {"count": plan.preview["count"], "branches": len(selected)}


async def branches_command(hass, state, connection, message):
    """Run on the HA event loop. There are no calls to the device transport."""
    if not connection.user.is_admin:
        raise ProtocolError("Import wymaga administratora HA.")
    async with state["names_lock"], AsyncExitStack() as locks:
        entries = dict(state["entries"])
        for key in sorted(entries):
            await locks.enter_async_context(entries[key][1].names_lock)
        if (entries.keys() != state["entries"].keys()
                or any(pair is not state["entries"][key] for key, pair in entries.items())):
            raise ProtocolError(_STALE)
        cache = state.setdefault("branch_imports", {})
        if message["action"] == "branches_preview":
            return _preview(hass, state, connection, message, cache)
        if message["action"] != "branches_apply":
            raise ProtocolError("Nieprawidłowa operacja importu.")
        return await _commit(hass, state, _take(cache, connection, message))
