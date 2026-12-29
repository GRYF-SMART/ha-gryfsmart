"""Independent snapshots. Only the read operations defined here can be retried."""

import asyncio
import re
import time
from dataclasses import dataclass, field

from .monitor import Attempts
from .protocol import ProtocolError, csv, find


@dataclass(frozen=True)
class Query:
    key: str
    command: str
    reply: str
    channel: int = 0

    def matches(self, line, address):
        prefix, _, body = line.partition("=")
        if prefix != self.reply and not (self.reply == "O" and prefix == "o"):
            return False
        return body.startswith(f"{address},{self.channel}," if self.channel else f"{address},")


def queries(m):
    """Build the poll plan from model capabilities, never from user input."""
    a = m.id
    yield Query("identity", f"AT+Find={a}", "AT+Find")
    if m.mini:
        if m.mini_io:
            yield Query("outputs", f"AT+GetOut={a}", "O")
            for n in range(1, m.temperatures + 1):
                yield Query("temperatures", csv("ReadTemp", a, n), "T", n)
        return
    if not m.old:
        yield Query("inputs", f"AT+GetInputs={a}", "I")
    if m.outputs and (not m.old or int(m.firmware) >= 11):
        yield Query("outputs", f"AT+GetOut={a}", "O")
    if m.old:
        return
    if m.pwm:
        yield Query("pwm", f"AT+GetPWM={a}", "PWM")
    for n in range(1, m.led_channels + 1):
        yield Query("led", f"AT+GetPWM={a},{n}", "PWM", n)
    if m.flags:
        yield Query("flags", csv("GetFlags", a), "Flags")
    for n in range(1, m.shutters + 1):
        yield Query("shutters", csv("GetRolState", a, n), "RolState", n)
    for n in range(1, m.thermostats + 1):
        yield Query("configs", csv("GetTempCfg", a, n), "TEMP", n)
        yield Query("thermostats", csv("GetTemp", a, n), "THERM", n)
    if m.model in ("R0808", "R0808-STM"):
        for n in (1, 2):
            yield Query("temperatures", csv("ReadTemp", a, n), "T", n)


@dataclass
class Health:
    next_check: float = 0
    received: float | None = None
    ms: int | None = None
    errors: int = 0
    last_error: str = ""
    failed: set = field(default_factory=set)
    uart: dict = field(default_factory=dict)
    history: list = field(default_factory=list)
    position_result: dict | None = None

    def success(self, elapsed=None):
        self.received = time.time()
        if elapsed is not None:
            self.ms = round(elapsed * 1000)

    def error(self, command, reason):
        self.errors += 1
        self.last_error = f"{command} · {reason}"


def io_report(client, line):
    match = re.fullmatch(r"IOERROR=(\d{1,2}),(\d),(\d{1,5}),(\d{1,5})", line)
    if match:
        addr, port, tx, rx = map(int, match.groups())
        if addr in client.modules:
            previous = client.health[addr].uart.get(port)
            if (tx or rx) and (not previous or (tx, rx) != (previous["tx"], previous["rx"])):
                client.monitor.uart_error(addr, port, tx, rx)
            client.health[addr].uart[port] = {"tx": tx, "rx": rx, "at": time.time()}


def forget(state, query):
    """An old sample must never become current when an unrelated report arrives."""
    if query.key == "identity":
        return
    if query.channel:
        getattr(state, query.key).pop(query.channel, None)
    else:
        setattr(state, query.key, None)


def accessible(state, key):
    kind, _, channel = key.partition("_")
    if kind in ("input", "event"):
        return state.inputs is not None
    if kind == "relay":
        return state.outputs is not None
    if kind == "flag":
        return state.flags is not None
    if kind == "pwm":
        return state.pwm is not None
    if kind == "cover":
        return int(channel) in state.shutters
    if kind == "thermostat":
        return int(channel) in state.thermostats and int(channel) in state.configs
    return True


def status(client, m):
    state = client.store.states[m.id]
    health = client.health[m.id]
    available = client.connected and state.online and not state.mismatch
    groups = {}
    for q in queries(m):
        key = "thermostats" if q.key == "configs" else q.key
        ok = q not in health.failed
        if q.key != "identity":
            value = getattr(state, q.key)
            ok = ok and (q.channel in value if q.channel else value is not None)
        groups.setdefault(key, []).append(available and ok)
    return {
        "quality": client.monitor.metrics(m.id),
        "position": m.position,
        "observed": health.position_result,
        "mismatch": state.mismatch,
        "groups": {k: "ok" if all(v) else "partial" if any(v) else "missing" for k, v in groups.items()},
        "received": health.received, "ms": health.ms,
        "errors": health.errors, "last_error": health.last_error,
        "missing": sorted(q.command for q in health.failed),
        "uart": health.uart, "history": health.history,
        "outputs": state.outputs if available else None,
        "pwm": state.pwm[0] if available and state.pwm else None,
        "led": {k: v[0] for k, v in state.led.items()} if available else {},
    }


async def attempt(client, module, query, attempts=None):
    """Only poll reads are retried. Never replay a mutation or a config session."""
    address = module.id
    health = client.health[address]
    state = client.store.states[address]

    def accept(line):
        if not query.matches(line, address):
            return False
        if query.key == "identity":
            return re.fullmatch(r"AT\+Find=\d+,\d+,[A-Za-z0-9-]+", line) is not None
        return client.store.apply(line) is not None

    try:
        with client.monitor.track(address, query.command, attempts):
            try:
                line = await client.request(query.command, accept, tracked=True)
            except ProtocolError as error:
                # The Mini replies with RuleERROR when a probe has no valid sample.
                if not (module.mini_io and query.key == "temperatures" and str(error) == f"RuleERROR={address}"):
                    raise
                forget(state, query)
                health.failed.discard(query)
                client.on_change()
                return True
            if query.key == "identity":
                try:
                    actual = find(line)
                except ProtocolError:
                    state.mismatch = True
                    state.online = False
                    raise
                if (actual is None or actual.id != address or actual.model != module.model
                        or actual.mini_io != module.mini_io):
                    state.mismatch = True
                    state.online = False
                    raise ProtocolError("Inny model lub adres")
                module.firmware = actual.firmware
        health.failed.discard(query)
        state.online = not state.mismatch
        return True
    except (TimeoutError, ProtocolError) as error:
        if not client.connected or client.service_active or client.recovery_pending:
            raise
        health.error(query.command, "brak odpowiedzi" if isinstance(error, TimeoutError) else str(error))
        return False


async def poll(client, modules, verify=True):
    """Two quick attempts, then one deferred pass after the other modules."""
    deferred = []
    for module in modules:
        state = client.store.states[module.id]
        if state.mismatch:
            continue
        plan = list(queries(module))[0 if verify else 1:]
        unanswered = 0
        for index, q in enumerate(plan):
            attempts = Attempts()
            ok = await attempt(client, module, q, attempts)
            if not ok and not state.mismatch:
                await asyncio.sleep(0.08)
                ok = await attempt(client, module, q, attempts)
            if state.mismatch:
                break
            if ok:
                unanswered = 0
            else:
                # Even if the scan is cancelled during the deferred round,
                # a failed group must not retain an old reading indefinitely.
                client.health[module.id].failed.add(q)
                forget(state, q)
                client.on_change()
                deferred.append((module, q, attempts))
                unanswered += 1
                # Bound time spent on a completely silent node. Probe both
                # outputs and PWM even if identification and inputs time out.
                if unanswered >= 4 and unanswered == index + 1:
                    for skipped in plan[index + 1:]:
                        forget(state, skipped)
                        client.health[module.id].failed.add(skipped)
                    break
    if deferred:
        await asyncio.sleep(0.12)
    for module, q, attempts in deferred:
        state = client.store.states[module.id]
        if state.mismatch or q not in client.health[module.id].failed:
            continue
        if not await attempt(client, module, q, attempts):
            client.health[module.id].failed.add(q)
            forget(state, q)
    for module in modules:
        state = client.store.states[module.id]
        health = client.health[module.id]
        if (verify and module.position and not state.mismatch and not module.old and not module.mini
                and any(q.key == "identity" for q in health.failed)
                and time.monotonic() >= health.next_check):
            from .service_tools import info, position

            health.next_check = time.monotonic() + 300
            for check in (position, info):
                try:
                    await check(client, module)
                except (TimeoutError, ProtocolError):
                    if not client.connected or client.service_active or client.recovery_pending:
                        raise
                if state.mismatch:
                    break
        if state.mismatch or all(q in client.health[module.id].failed for q in queries(module)):
            state.online = False
            if state.mismatch:
                for query in queries(module):
                    forget(state, query)
    client.on_change()
