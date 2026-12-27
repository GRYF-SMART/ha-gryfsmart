"""One GRYF360 report from the existing hub. Only reset counters need a wire read."""

import asyncio
import re
import time

from .commands import CATALOG
from .const import PROFILES
from .protocol import ProtocolError

URL = "https://retusz.home.pl/gryf360/GRYF360.php"


def _mode(hub, expected):
    client = hub.client
    states = client.store.states
    if (
        not 1 <= len(expected) <= 35
        or expected.keys() != client.modules.keys()
        or expected.keys() != states.keys()
    ):
        return "mismatch"
    for mid, model in expected.items():
        module = client.modules[mid]
        if (
            type(mid) is not int
            or not 1 <= mid <= 35
            or model not in PROFILES
            or module.id != mid
            or module.model != model
            or states[mid].mismatch
            or type(states[mid].online) is not bool
            or not re.fullmatch(r"[0-9]{1,24}", str(module.firmware))
        ):
            return "mismatch"
    if client.service_active or client.recovery_pending:
        return "maintenance"
    if not client.connected or (hub.task and hub.task.done()):
        return "down"
    return "ok"


def _snapshot(client, expected):
    # A partial scan would count every omitted module as missing on the server.
    now = time.time()
    rows = []
    for mid in sorted(expected):
        online = client.store.states[mid].online
        health = client.health.get(mid)
        if health is None:
            return None
        if online:
            if health.received is None or not 0 <= now - health.received < 120:
                return None
        elif not health.failed:
            # A newly created or reconnecting state starts with online=False.
            return None
        rows.append({
            "id": mid,
            "model": expected[mid],
            "fw": str(client.modules[mid].firmware),
            "online": online,
        })
    return rows


def _counters(mid, replies):
    """Forward only the four summary fields, never serial history or arbitrary text."""
    for line in replies:
        if not isinstance(line, str) or len(line) > 256 or not line.startswith(f"RESET={mid},"):
            continue
        parts = line.split(",")[1:]
        fields = {k: v for k, _, v in (part.partition("=") for part in parts)}
        if (
            len(parts) != len(fields)
            or "INDEX" in fields
            or "END" in fields
            or fields.get("STORE") not in ("0", "OK")
        ):
            continue
        keys = ("BOOTS", "WDT", "SW")
        if all(
            re.fullmatch(r"[0-9]{1,10}", fields.get(k, "")) and int(fields[k]) <= 4294967295
            for k in keys
        ):
            return f"RESET={mid}," + ",".join(f"{k}={fields[k]}" for k in (*keys, "STORE"))
    return None


async def _scan(hub, expected):
    client = hub.client
    stream = client.writer
    try:
        async with asyncio.timeout(3), hub.wire_gate:
            if client.writer is not stream or _mode(hub, expected) != "ok":
                return None
            rows = _snapshot(client, expected)
    except TimeoutError:
        return None
    if not rows:
        return None

    spec = CATALOG["commands"].get("ResetStats", {})
    minimum = CATALOG["current_firmware"]
    counters = {}
    for row in rows:
        mid, model = row["id"], row["model"]
        if (
            not row["online"]
            or spec.get("mutation") is not False
            or model not in spec.get("models", ())
            or model not in minimum
            or int(row["fw"]) < minimum[model]
        ):
            continue
        # Never queue diagnostics behind service, polling or control requests.
        if hub.wire_gate.locked() or client.control_lock.locked() or client.lock.locked():
            break
        try:
            async with asyncio.timeout(1.5), hub.wire_gate:
                if client.writer is not stream or _mode(hub, expected) != "ok":
                    return None
                if not client.store.states[mid].online:
                    return None
                result = await client.protocol_command(mid, "ResetStats", [])
                value = _counters(mid, result["replies"])
                if value:
                    counters[mid] = value
        except (ProtocolError, OSError, TimeoutError):
            # A failed optional counter does not invalidate normal HA polling.
            break
        await asyncio.sleep(0.2)
    if (
        client.writer is not stream
        or _mode(hub, expected) != "ok"
        or hub.wire_gate.locked()
        or _snapshot(client, expected) != rows
    ):
        return None
    for row in rows:
        if row["id"] in counters:
            row["reset"] = counters[row["id"]]
    return rows


async def _upload(hass, token, body):
    from homeassistant.helpers.aiohttp_client import async_get_clientsession

    session = async_get_clientsession(hass)
    try:
        async with asyncio.timeout(8), session.post(
            URL, json=body, headers={"X-Gryf-Token": token}, allow_redirects=False
        ) as response:
            return response.status == 204
    except Exception:
        # Transport errors can contain private headers. Let cancellation propagate.
        return False


async def report_once(
    hass, hub, expected: dict[int, str], token: str, full: bool
) -> tuple[str, bool, bool]:
    """Return local mode, delivery acknowledged, complete scan attempted."""
    if not isinstance(token, str) or not re.fullmatch(r"[0-9a-f]{64}", token):
        return "mismatch", False, False
    mode = _mode(hub, expected)
    rows = None
    if full and mode == "ok":
        rows = await _scan(hub, expected)
        mode = _mode(hub, expected)
    if mode == "mismatch":
        return mode, False, False

    body = {"mode": mode}
    if rows:
        body["modules"] = rows
    elif mode == "ok" and (full or _snapshot(hub.client, expected) is None):
        # Waiting is a local UI state. Keep the heartbeat independent of the last scan.
        mode = "waiting"
    return mode, await _upload(hass, token, body), bool(rows)
