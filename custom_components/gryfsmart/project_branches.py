"""Pure preview of GRYFEXPERT labels for already configured HA connections."""

import re
import unicodedata
from collections import Counter
from dataclasses import dataclass

from .const import MINI_MODELS
from .project_names import project_fields, project_labels
from .protocol import ProtocolError

_SHARED_MAC = "02:47:52:06:06:01"
_MISSING = (
    "Brak zgodnego połączenia. Sprawdź model i ID modułów lub dodaj połączenie w "
    "Ustawienia → Urządzenia i usługi → GRYFSMART → Dodaj wpis."
)


@dataclass(frozen=True)
class ImportPlan:
    """Only preview goes to the frontend. No partial updates for an incomplete plan."""

    preview: dict
    updates: dict
    titles: dict


def _text(value, limit):
    if (not isinstance(value, str) or not value.strip() or len(value) > limit
            or any(unicodedata.category(char) in {"Cc", "Cs"} for char in value)):
        raise ProtocolError("Nieprawidłowa nazwa, adres lub identyfikator gałęzi")
    return unicodedata.normalize("NFC", value.strip())


def _host(value):
    return _text(value, 255).rstrip(".").casefold() if value else ""


def _mac(value):
    if not value:
        return ""
    if not isinstance(value, str) or not re.fullmatch(r"(?:[a-fA-F0-9]{2}:){5}[a-fA-F0-9]{2}", value):
        raise ProtocolError("Nieprawidłowy format MAC bramki")
    if int(value[:2], 16) & 1 or value == "00:00:00:00:00:00":
        raise ProtocolError("Nieprawidłowy MAC bramki")
    return value.lower() if value != _SHARED_MAC else ""


def _same_model(left, right):
    return left == right or (left in MINI_MODELS and right in MINI_MODELS)


def _branch_route(connection, devices):
    route = project_fields(connection)
    mode = route.get("mode")
    if mode not in ("COM", "TCP", "HA", "RTI"):
        raise ProtocolError("Nieprawidłowy typ połączenia gałęzi")
    if mode != "TCP":
        # COM numbers are machine-specific. HA and RTI addresses denote bridges, not gateways.
        return "", "", None
    host = _host(route.get("host"))
    port = route.get("tcpport", 5002)
    if type(port) is not int or not 1 <= port <= 65535:
        raise ProtocolError("Nieprawidłowy port TCP gałęzi")
    if route.get("gateway") is None:
        return host, "", port
    binding = project_fields(route["gateway"])
    mac = _mac(binding.get("mac"))
    model = binding.get("model")
    if (not mac or not host or model not in ("ETH0606T", *MINI_MODELS)
            or not _same_model(model, devices.get(1))
            or _host(binding.get("host", host)) != host or binding.get("port", port) != port):
        raise ProtocolError("Powiązanie MAC nie zgadza się z bramką ID 1 lub jej adresem")
    return host, mac, port


def _entry_route(entry, hub):
    settings = dict(entry.data) | dict(entry.options)
    host = _host(settings.get("host")) if settings.get("connection") == "ethernet" else ""
    configured = _mac(settings.get("gateway_mac"))
    detected = _mac(getattr(hub.client, "gateway_mac", None))
    head = hub.client.modules.get(1)
    model = settings.get("gateway_model")
    if ((configured and detected and configured != detected)
            or (model and (head is None or not _same_model(model, head.model)))):
        return None  # The connection no longer points at its configured gateway.
    return host, detected or configured


def _devices(branch, legacy):
    devices = branch.get("devices")
    if not isinstance(devices, list) or not 1 <= len(devices) <= 35:
        raise ProtocolError("Każda importowana gałąź musi zawierać od 1 do 35 modułów")
    models = {}
    for item in devices:
        device = project_fields(item)
        address, model = device.get("id"), device.get("model")
        if type(address) is not int or not 1 <= address <= 35 or address in models:
            raise ProtocolError("Nieprawidłowy lub powtórzony ID modułu w jednej gałęzi")
        if not isinstance(model, str) or not model:
            raise ProtocolError("Brak modelu modułu w projekcie")
        if not legacy and address != 1 and model in ("ETH0606T", *MINI_MODELS):
            raise ProtocolError("Bramka Ethernet musi mieć ID 1 w gałęzi")
        models[address] = model
    return models


def _targets(host, mac, routes):
    """Use only stable identity or an unambiguous host, never infer from ID alone."""
    valid = {key: route for key, route in routes.items() if route is not None}
    if mac:
        matches = [key for key, route in valid.items() if route[1] == mac]
        if len(matches) > 1:
            raise ProtocolError("Więcej niż jedno połączenie HA ma adres MAC tej bramki")
        if matches:
            return matches, "Zgodny MAC bramki"
    # The HA data port (normally 5000) can differ from the Windows service port (5002).
    local = [key for key, route in valid.items() if host and route[0] == host]
    if mac:
        # A known different MAC must not be overridden by a matching IP or a manual choice.
        return [key for key in local if not valid[key][1]], ""
    if local:
        return local, "Zgodny adres bramki" if len(local) == 1 else ""
    return list(valid), ""


def plan_import(project, entries, mapping=None):
    """Resolve labels per branch without reading hardware, storing data or changing HA state."""
    root = project_fields(project)
    schema = root.get("schemaversion", 1)
    if type(schema) is not int or schema not in (1, 2):
        raise ProtocolError("Nieobsługiwana wersja projektu GRYFEXPERT")
    legacy = schema == 1
    if legacy:
        if "branches" in root:
            raise ProtocolError("Projekt z gałęziami wymaga wersji 2")
        branches = [root]
    else:
        branches = root.get("branches")
        if not isinstance(branches, list) or not branches or "devices" in root or "connection" in root:
            raise ProtocolError("Nieprawidłowa struktura projektu z gałęziami")
    if mapping is None:
        mapping = {}
    if not isinstance(mapping, dict) or not all(isinstance(v, str) for v in mapping.values()):
        raise ProtocolError("Nieprawidłowe przypisania gałęzi")
    routes = {key: _entry_route(entry, hub) for key, (entry, hub) in entries.items()}
    choices = [{"entry": k, "title": e.title} for k, (e, _) in entries.items()]
    rows, updates, titles = [], {}, {}
    ids, names, macs, endpoints = set(), set(), set(), set()
    for source in branches:
        branch = project_fields(source)
        bid = "legacy" if legacy else _text(branch.get("id"), 80)
        name = "Projekt bez gałęzi" if legacy else _text(branch.get("name"), 60)
        if bid.casefold() in ids or name.casefold() in names:
            raise ProtocolError("Powtórzona nazwa lub identyfikator gałęzi")
        ids.add(bid.casefold())
        names.add(name.casefold())
        models = _devices(branch, legacy)
        route = branch.get("connection", {"mode": "COM"} if legacy else None)
        host, mac, port = _branch_route(route, models)
        if (mac and mac in macs) or (host and (host, port) in endpoints):
            raise ProtocolError("Powtórzony MAC lub adres i port bramki w projekcie")
        macs.add(mac)
        endpoints.add((host, port))
        possible, auto = _targets(host, mac, routes)
        labels = {"devices": branch["devices"]}
        if "roomgroups" in root:
            labels["roomgroups"] = root["roomgroups"]
        candidates = []
        for key in possible:
            modules = entries[key][1].client.modules
            if all(i in modules and modules[i].labels_match(m) for i, m in models.items()):
                candidates.append(key)
        selected = mapping.get(bid)
        if selected and selected not in candidates:
            raise ProtocolError(f"Gałąź „{name}” nie pasuje do wybranego połączenia HA")
        reason = "Przypisano ręcznie" if selected else ""
        if selected is None and auto and len(candidates) == 1:
            selected, reason = candidates[0], auto
        count = 0
        if selected:
            update = project_labels(labels, entries[selected][1].client.modules)
            count = sum(len(record["names"]) for record in update.values())
            updates[selected] = update
            if not legacy:
                titles[selected] = name
        else:
            reason = "Wybierz połączenie dla tej gałęzi." if candidates else _MISSING
        rows.append({"id": bid, "name": name, "entry": selected or None,
                     "candidates": candidates, "reason": reason, "count": count, "modules": len(models)})
    if mapping.keys() - {row["id"] for row in rows}:
        raise ProtocolError("Wskazano nieznaną gałąź projektu")
    targets = Counter(row["entry"] for row in rows)
    unchanged = {unicodedata.normalize("NFC", item["title"].strip()).casefold()
                 for item in choices if item["entry"] not in titles}
    ready = True
    for row in rows:
        if not row["entry"]:
            ready = False
        elif targets[row["entry"]] > 1:
            row["reason"] = "Dwie gałęzie wskazują to samo połączenie. Wybierz różne wpisy."
            ready = False
        elif not legacy and row["name"].casefold() in unchanged:
            row["reason"] = "Nazwa gałęzi jest już używana przez inne połączenie HA."
            ready = False
    preview = {"ready": ready, "branches": rows, "entries": choices,
               "count": sum(row["count"] for row in rows)}
    return ImportPlan(preview, updates if ready else {}, titles if ready else {})
