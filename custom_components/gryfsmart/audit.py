"""Administrator's read-only audit. No automatic changes to project or hardware."""

import asyncio
import hashlib
import json
import time

from . import polling, project_rules, rules
from .protocol import ProtocolError, checked, csv
from .service_tools import info, inspect_module, position


def signature(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()[:16]


def review(address, rows, modules):
    notes, effects = [], {}
    for number, rule in rows.items():
        targets = [(address, rule["actions"])]
        for index, slot in enumerate(rule["slots"], 1):
            target, kind, data = slot["target"], slot["type"], slot["data"]
            if not kind:
                continue
            label = f"R{number} slot {index} → ID {target}"
            if target not in modules:
                notes.append(label + " poza instalacją")
            if kind in (1, 2, 3):
                actions = data[::2] if kind == 1 else data
                if not any(actions):
                    notes.append(label + " bez akcji")
                targets.append((target, actions))
        if not rule["enabled"]:
            continue
        for key, mask in enumerate(rule["events"], 1):
            for target, actions in targets:
                for channel, action in enumerate(actions, 1):
                    if not action or not mask:
                        continue
                    dest = key, target, channel
                    for old_number, old_mask, old_action in effects.get(dest, ()):
                        if mask & old_mask and (old_action != action or action == 3):
                            notes.append(f"WE{key} R{old_number}/R{number} → ID {target} kanał {channel} · sprawdź warunki")
                    effects.setdefault(dest, []).append((number, mask, action))
    return list(dict.fromkeys(notes))[:100]


def compare(project, modules, reports):
    get = project_rules._get
    devices = get(project, "devices")
    if not isinstance(devices, list) or not 1 <= len(devices) <= 35:
        raise ProtocolError("Nieprawidłowa lista modułów")
    by_id = {}
    for device in devices:
        key = rules.integer(get(device, "id"), 1, 35)
        if key in by_id:
            raise ProtocolError("Powtórzony ID w projekcie")
        by_id[key] = device
    result = {}
    for address in sorted(set(modules) | set(by_id)):
        device, scan = by_id.get(address), reports.get(address)
        diff = []
        result[address] = diff
        if not device or address not in modules:
            diff.append("Brak w projekcie" if not device else "Brak w HA")
            continue
        if not scan or not scan.get("rules"):
            diff.append("Brak odczytu reguł")
            continue
        if get(device, "model") != scan["model"]:
            diff.append("Niezgodny model")
            continue
        for key in ("position", "firmware"):
            if str(get(device, key, "")) != str(scan[key]):
                diff.append(f"{key} · projekt {str(get(device, key, '—'))[:20]} / moduł {scan[key]}")
        config = get(device, "configuration")
        for group, fields in (("inputs", ("shortTicks", "longTicks")), ("shutters", ("openTicks", "closeTicks"))):
            items = get(config, group, [])
            for n, actual in scan[group].items():
                if not isinstance(items, list) or len(items) < n or [get(items[n-1], k, None) for k in fields] != actual:
                    diff.append(f"{group} {n} · różne czasy lub brak danych")
        if scan["errors"]:
            diff.append("Niepełny odczyt · sprawdź raport")
        for n, actual in scan["rules"].items():
            try:
                wanted = project_rules.read_rule(project, modules, address, n)["configuration"]
            except (ProtocolError, TypeError, ValueError, KeyError):
                diff.append(f"R{n} · niezgodny format projektu")
                continue
            if actual != wanted:
                diff.append(f"R{n} · " + ", ".join(k for k in actual if wanted.get(k) != actual[k]))
    return result


async def timing(client, key, address, channel):
    prefix = f"{key}={address},{channel},"
    line = await client.request(csv("Get" + key, address, channel), lambda s: s.startswith(prefix))
    values = checked(line.split("=", 1)[1])
    if len(values) != 4:
        raise ProtocolError("Nieprawidłowa odpowiedź czasowa")
    return values[2:]


async def inspect(client, module, row):
    address = module.id
    if module.old or module.mini:
        raise ProtocolError("Model bez odczytu reguł")
    await polling.poll(client, [module])
    health = client.health[address]
    state = client.store.states[address]
    if state.mismatch:
        raise ProtocolError("Niezgodny adres lub model")
    verified = not any(q.key == "identity" for q in health.failed)
    row["find"] = verified
    for name, check in (("Discovery", position), ("Info", info)):
        if name == "Discovery" and not module.position:
            continue
        try:
            await check(client, module)
            row[name] = True
            if name == "Discovery":
                verified = True
        except (TimeoutError, ProtocolError):
            row[name] = False
        if state.mismatch:
            raise ProtocolError("Niezgodny adres lub model")
    if not verified:
        raise ProtocolError("Brak potwierdzenia tożsamości przez Find lub Discovery")
    row["firmware"] = module.firmware
    try:
        await inspect_module(client, module, "history", False)
        row["reset"] = health.history[:1]
    except (TimeoutError, ProtocolError):
        row["reset"] = None
    for group, count, key in (("inputs", module.inputs, "KeyTime"), ("shutters", module.shutters, "RolTime"),
                              ("rules", 16, "Rule")):
        failed = 0
        for n in range(1, count + 1):
            if client.service_active or client.recovery_pending or not client.connected or state.mismatch:
                raise ProtocolError("Utracono dostęp do modułu")
            try:
                async with client.control_lock:
                    value = (await rules.read_rule(client, module, n) if key == "Rule"
                             else await timing(client, key, address, n))
                row[group][n] = value
                failed = 0
            except (TimeoutError, ProtocolError) as error:
                row["errors"].append(f"{key} {n} · {str(error)[:110] or 'brak odpowiedzi'}")
                failed += 1
                if failed >= 2 and isinstance(error, TimeoutError):
                    row["errors"].append(f"{key} · przerwano po dwóch przekroczeniach czasu")
                    break
            await asyncio.sleep(0)


async def scan(hub, addresses):
    client = hub.client
    for address in addresses:
        module = client.modules[address]
        row = dict(model=module.model, position=module.position, firmware=module.firmware,
                   rules={}, inputs={}, shutters={}, errors=[], at=time.time())
        try:
            async with asyncio.timeout(90):
                async with hub.wire_gate:
                    if client.service_active or client.recovery_pending or not client.connected:
                        raise ProtocolError("Port zajęty lub rozłączony")
                    await inspect(client, module, row)
        except (OSError, TimeoutError, ProtocolError, ValueError) as error:
            row["errors"].append(str(error)[:140] or "Limit czasu audytu")
        row["warnings"] = review(address, row["rules"], client.modules)
        row["groups"] = polling.status(client, module)["groups"]
        client.monitor.probes[address] = row
        if not client.connected or client.service_active or client.recovery_pending:
            break
        await asyncio.sleep(0.15)


def operation(hub, mode, address=None, project=None):
    client = hub.client
    if address is not None and address not in client.modules:
        raise ProtocolError("Nieznany moduł")
    if mode in ("start", "stop", "report"):
        return client.monitor.command(mode, address)
    reports = client.monitor.probes
    running = hub.audit_task is not None and not hub.audit_task.done()
    if mode == "scan":
        if running or client.service_active or client.recovery_pending or not client.connected:
            raise ProtocolError("Audyt trwa, port jest zajęty lub rozłączony")
        reports.clear()
        targets = [address] if address else sorted(client.modules)
        hub.audit_task = hub.entry.async_create_background_task(hub.hass, scan(hub, targets), "GRYFSMART audit")
        return {"running": True, "targets": targets}
    if mode == "compare":
        if running or not project or not reports:
            raise ProtocolError("Najpierw zakończ audyt i wybierz projekt")
        return {"differences": compare(project, client.modules, reports)}
    result = {}
    for key, row in reports.items():
        if address and address != key:
            continue
        if mode == "details":
            result[key] = row
        elif mode == "fingerprints":
            result[key] = " ".join(signature(row["rules"][n]) if n in row["rules"] else "-" for n in range(1, 17))
        else:
            result[key] = {k: v for k, v in row.items() if k not in ("rules", "inputs", "shutters", "groups")}
            result[key].update(read=len(row["rules"]), enabled=[n for n, r in row["rules"].items() if r["enabled"]],
                               keys=len(row["inputs"]), covers=len(row["shutters"]),
                               missing=[k for k, v in row["groups"].items() if v != "ok"])
    return {"running": running, "modules": result}
