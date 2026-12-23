"""GRYFEXPERT administrator diagnostics over the integration's existing connection."""

import asyncio
import re
import time

from .commands import build
from .monitor import Attempts
from .polling import attempt, forget, poll, queries
from .protocol import ProtocolError, chain


async def info(client, module):
    address = module.id
    line = await client.request(f"AT+Info={address}",
                                lambda s: s.startswith((f"ID={address},FW=", f"INFO={address},")))
    model = re.search(r",MODEL=([a-zA-Z0-9-]+)(?:,|$)", line)
    if not model:
        raise ProtocolError("Info bez modelu")
    if model[1].upper() != module.model:
        state = client.store.states[address]
        state.online, state.mismatch = False, True
        for query in queries(module):
            forget(state, query)
        client.on_change()
        raise ProtocolError("Info wskazuje inny model")
    return model[1]


async def position(client, module):
    started = time.monotonic()
    ok = False
    try:
        with client.monitor.track(module.id, "AT+Discovery="):
            result = await _position(client, module)
            if client.store.states[module.id].mismatch:
                client.monitor.outcome(module.id, "AT+Discovery=", started,
                                       ProtocolError("Niezgodny model lub adres na pozycji"))
        ok = not client.store.states[module.id].mismatch
        return result
    finally:
        client.monitor.result(module.id, "Discovery", ok, round((time.monotonic() - started) * 1000))


async def _position(client, module):
    """Probe the saved hop, without assigning an ID or replacing the installation."""
    if module.gateway and not module.position:
        result = await client.identity()
    else:
        if not 1 <= module.position <= 35:
            raise ProtocolError("Brak zapisanej pozycji w łańcuchu")
        client.sequence = client.sequence % 65535 + 1
        seq = f"{client.sequence:X}"
        line = await client.request(
            f"AT+Discovery={module.position - 1:X},{seq}",
            lambda reply: reply.startswith(f"Chain={seq},"),
        )
        result = chain(line, seq, module.position)
    state = client.store.states[module.id]
    health = client.health[module.id]
    health.position_result = {
        "id": result.id, "model": result.model, "firmware": result.firmware, "at": time.time(),
    }
    state.mismatch = (module.id, module.model) != (result.id, result.model)
    if state.mismatch:
        state.online = False
        for query in queries(module):
            forget(state, query)
        health.error("Discovery", f"Wykryto {result.model} ID {result.id}")
    else:
        health.success()
        module.firmware = result.firmware
    client.on_change()
    return result


async def restart(client, module):
    """No automatic resend, including when the acknowledgement is lost."""
    address = module.id
    async with client.control_lock:
        await position(client, module)
        state = client.store.states[address]
        if state.mismatch:
            raise ProtocolError("Inny model lub adres na tej pozycji. Restart zablokowany.")
        cmd, _ = build(module, "RST", [])
        for query in queries(module):
            forget(state, query)
        state.online = False
        client.on_change()
        try:
            await client.request(cmd, lambda line: line == f"ResetOK={address}", mutation=True, timeout=5)
        except (TimeoutError, ProtocolError, OSError) as exc:
            raise ProtocolError("Brak potwierdzenia restartu. Nie ponowiono polecenia.") from exc
        client.health[address].uart.clear()
        client.health[address].history.clear()
        await asyncio.sleep(1)
        try:
            await position(client, module)
            if state.mismatch:
                raise ProtocolError("Zmieniona tożsamość po restarcie")
            await poll(client, [module])
        except (TimeoutError, ProtocolError, OSError, ValueError) as exc:
            raise ProtocolError("Odebrano ResetOK. Nie potwierdzono powrotu modułu.") from exc
    return "Odebrano ResetOK. Potwierdzono adres i model po restarcie."


async def inspect_module(client, module, action, confirmed):
    address = module.id
    state = client.store.states[address]
    if action == "position":
        result = await position(client, module)
        return f"Wykryto {result.model} · ID {result.id} · FW {result.firmware}"
    if state.mismatch:
        raise ProtocolError("Sprawdź pozycję. Adres lub model nie zgadza się z instalacją.")
    if action == "restart":
        if confirmed is not True:
            raise ProtocolError("Wymagane potwierdzenie restartu")
        return await restart(client, module)
    if action == "history":
        report = await client.protocol_command(address, "ResetStats", [])
        rows = []
        for line in report["replies"]:
            fields = dict(part.split("=", 1) for part in line.split(",")[1:] if "=" in part)
            if "BOOTS" in fields:
                rows.append({k: fields[k][:30] for k in (
                    "INDEX", "BOOTS", "SW", "WDT", "MCUSR", "PLANNED", "LAST", "CAUSE", "STORE"
                ) if k in fields})
        if not rows:
            raise ProtocolError("Brak danych o restartach")
        client.health[address].history = rows[:17]
        return "Odczytano historię restartów."
    if action == "module":
        await poll(client, [module])
        return "Zakończono test modułu."
    if action not in ("outputs", "pwm"):
        raise ProtocolError("Nieznana operacja")
    selected = [q for q in queries(module) if q.key in (("pwm", "led") if action == "pwm" else ("outputs",))]
    if not selected:
        raise ProtocolError("Moduł nie udostępnia tego odczytu")
    health = client.health[address]
    for q in selected:
        attempts = Attempts()
        for pause in (0, 0.08, 0.12):
            if pause:
                await asyncio.sleep(pause)
            if await attempt(client, module, q, attempts):
                break
        else:
            health.failed.add(q)
            forget(state, q)
    client.on_change()
    return f"Potwierdzone odczyty {sum(q not in health.failed for q in selected)}/{len(selected)}."


async def service(hub, address, action, confirmed=False):
    client = hub.client
    async with asyncio.timeout(5):
        await hub.wire_gate.acquire()
    try:
        if client.service_active or client.recovery_pending or not client.connected:
            raise ProtocolError("Port zajęty lub rozłączony. Sprawdź sesję GRYFEXPERT i stan Flash.")
        if type(address) is not int or address not in client.modules:
            raise ProtocolError("Nieznany moduł")
        async with asyncio.timeout(110):
            return await inspect_module(client, client.modules[address], action, confirmed)
    except TimeoutError as error:
        raise ProtocolError(f"ID {address} · przekroczono czas oczekiwania na odpowiedź") from error
    finally:
        hub.wire_gate.release()
