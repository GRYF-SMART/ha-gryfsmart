"""Per-entry, bounded, in-memory diagnostics. Never record the service stream."""

import asyncio
import re
import secrets
import time
from collections import defaultdict, deque
from contextlib import contextmanager

from .protocol import ProtocolError

# Only numeric status, rule and identity frames. No names, cloud, terminal,
# network config, bridge traffic, arbitrary payloads, serials or firmware data.
RX = re.compile(rb"^(?:AT\+Find|I|O|o|R|PWM|PS|PL|RolTime|RolState|KeyTime|Flags|T|TEMP|THERM|IOERROR|RESET|Rule(?:Remote|Flags|Time|Temp|PWM)?|RuleERROR|SaveERROR|PWMERROR)=(\d{1,2})(?:,|$)")
TX = re.compile(r"^AT\+(?:Find|Info|ResetStats|Get(?:Inputs|Out|PWM|Flags|RolState|RolTime|KeyTime|Temp|TempCfg|Rule(?:Remote|Time|Flags|Temp|PWM)?)|ReadTemp)=\d+(?:,\d+)*$")


class Attempts:
    """One logical command including deferred reads, never shared across polls."""

    def __init__(self):
        self.previous = None
        self.number = 0


def reason(error):
    # Never persist arbitrary wire data, exception text or command parameters.
    if isinstance(error, TimeoutError):
        return "Przekroczono czas oczekiwania"
    if isinstance(error, asyncio.CancelledError):
        return "Przerwano odczyt lub zapis"
    if isinstance(error, OSError):
        return "Błąd połączenia"
    value = str(error)
    for code in ("RuleERROR", "SaveERROR", "PWMERROR", "IOERROR"):
        if value.startswith(code + "="):
            return code
    if "SERVICE_BUSY" in value or "serwisowa" in value:
        return "Port zajęty przez sesję serwisową"
    if "connection closed" in value or "disconnected" in value:
        return "Rozłączono port"
    if "model" in value.lower() or "tożsamość" in value.lower():
        return "Niezgodny model lub adres"
    return "Nieprawidłowa odpowiedź modułu"


class Monitor:
    def __init__(self):
        self.until = 0
        self.frames = deque(maxlen=1500)
        self.events = deque(maxlen=150)
        self.last_key = {}
        self.stats = defaultdict(lambda: deque(maxlen=24))
        self.probes = {}
        self.last = {}
        self.results = defaultdict(dict)
        self.tail = bytearray()
        self.long = False
        self.bad = 0
        self.started = time.time()
        self.failures = deque(maxlen=500)
        self.on_failure = None
        self.input_epoch = secrets.token_hex(8)
        self.input_sequence = 0
        self.inputs = deque(maxlen=128)

    @contextmanager
    def track(self, address, command, attempts=None):
        started = time.monotonic()
        try:
            yield
        except (OSError, TimeoutError, ProtocolError, asyncio.CancelledError) as error:
            self.outcome(address, command, started, error, attempts)
            raise
        else:
            if attempts and attempts.previous:
                self.outcome(address, command, started, None, attempts)

    def outcome(self, address, command, started, error, attempts=None):
        if not address:
            return
        now = time.time()
        if attempts is not None:
            attempts.number += 1
            if attempts.previous is not None:
                attempts.previous.update(retry_ok=error is None, retry_at=now)
        if error is not None:
            match = re.match(r"^AT\+([A-Za-z0-9]{1,32})=", command)
            # Only numeric read arguments from the same allowlist as the monitor.
            safe = command if TX.fullmatch(command) else "AT+" + (match[1] if match else "?")
            row = {"at": now, "id": address, "command": safe, "reason": reason(error),
                   "ms": round(1000 * (time.monotonic() - started)),
                   "attempt": attempts.number if attempts else 1, "retry_ok": None, "retry_at": None}
            self.failures.append(row)
            if attempts is not None:
                attempts.previous = row
        if self.on_failure and (error is not None or (attempts and attempts.previous)):
            self.on_failure()

    def uart_error(self, address, port, tx, rx):
        self.failures.append({"at": time.time(), "id": address, "command": "IOERROR",
                              "reason": f"UART {port} · TX {tx} · RX {rx}", "ms": None,
                              "attempt": None, "retry_ok": None, "retry_at": None})
        if self.on_failure:
            self.on_failure()

    def input_changes(self, epoch=None, after=None):
        # The first call sets a cursor. Never treat older events as a new press.
        if epoch is not None and (epoch != self.input_epoch or type(after) is not int
                                  or not self.input_sequence - len(self.inputs) <= after <= self.input_sequence):
            raise ProtocolError("Przerwa w nasłuchu. Włącz wykrywanie ponownie.")
        return {"epoch": self.input_epoch, "cursor": self.input_sequence,
                "events": [] if epoch is None else [e for e in self.inputs if e["seq"] > after]}

    def start(self):
        self.frames.clear()
        self.bad = 0
        self.tail.clear()
        self.long = False
        self.until = time.monotonic() + 86400

    def stop(self):
        self.until = 0
        self.tail.clear()

    def record(self, addr, direction, data, issue=""):
        if self.until > time.monotonic():
            self.frames.append({"at": time.time(), "id": addr, "dir": direction,
                                "ascii": data.decode("ascii", "replace"),
                                "hex": data.hex(" "), "note": issue})

    def receive(self, data):
        if self.until <= time.monotonic():
            return
        for char in data:
            if char not in (10, 13):
                if len(self.tail) < 200:
                    self.tail.append(char)
                else:
                    self.long = True
                continue
            if not self.tail:
                continue
            raw = bytes(self.tail)
            note = ("ponad 199 bajtów" if self.long or len(raw) > 199 else
                    "znak spoza ASCII" if any(c < 32 or c > 126 for c in raw) else "")
            self.tail.clear()
            self.long = False
            if note:
                self.bad += 1
            match = RX.match(raw)
            if match and (re.fullmatch(rb"[A-Za-z]+=[0-9,-]+", raw)
                          or re.fullmatch(rb"AT\+Find=\d+,\d+,[A-Za-z0-9-]+", raw)
                          or re.fullmatch(rb"RESET=\d+(?:,(?:INDEX|BOOTS|SW|WDT|MCUSR|PLANNED|END)=[0-9A-Fa-f]+)+", raw)):
                self.record(int(match[1]), "RX", raw + bytes([char]), note)
            elif match:
                self.record(int(match[1]), "RX", b"", note or "ukryta treść lub błędny format ramki")
            elif raw.startswith((b"ID=", b"INFO=", b"Chain=")):
                self.record(None, "RX", b"", note or "dane identyfikacyjne ukryte")
            elif note or raw.lower().startswith(b"at+find"):
                self.record(None, "RX", b"", note or "nietypowa odpowiedź Find")

    def complete(self, address, command, started, ok):
        if not TX.fullmatch(command) or not address:
            return
        elapsed = round(1000 * (time.monotonic() - started))
        hour = int(time.time() // 3600)
        bucket = self.stats[address]
        if not bucket or bucket[-1][0] != hour:
            bucket.append([hour, 0, 0, 0])
        b = bucket[-1]
        b[1] += 1
        if ok:
            b[2] += 1
            b[3] += elapsed
        else:
            self.record(address, "ERR", command.encode(), f"brak potwierdzenia · {elapsed} ms")
        self.last[address] = {"command": command, "ms": elapsed, "ok": ok, "at": time.time()}
        self.result(address, command[3:].split("=")[0], ok, elapsed)

    def result(self, address, key, ok, elapsed):
        row = self.results[address].setdefault(key, {"attempts": 0, "errors": 0})
        row.update(at=time.time(), ok=ok, ms=elapsed, attempts=row["attempts"] + 1,
                   errors=row["errors"] + int(not ok))

    def metrics(self, address):
        minimum = int(time.time() // 3600) - 23
        rows = [r for r in self.stats.get(address, ()) if r[0] >= minimum]
        total, good, duration = (sum(r[i] for r in rows) for i in (1, 2, 3))
        return {"reads": total, "errors": total - good,
                "success": round(100 * good / total, 1) if total else None,
                "mean_ms": round(duration / good) if good else None}

    def observe(self, address, events, previous, current):
        now = time.monotonic()
        for channel, event in events:
            if event in ("short_press", "long_press", "closed", "opened"):
                self.input_sequence += 1
                self.inputs.append({"seq": self.input_sequence, "id": address, "channel": channel,
                                    "event": event, "at": time.time()})
            if event in ("short_press", "long_press"):
                key = f"WE{channel} " + ("krótkie" if event == "short_press" else "długie")
                self.last_key[address] = now, key
                self.events.append({"id": address, "at": time.time(), "event": key})
        if previous is None or current is None or previous == current:
            return
        then, key = self.last_key.get(address, (-10, ""))
        for index, (old, value) in enumerate(zip(previous, current, strict=False), 1):
            if old != value:
                row = {"id": address, "at": time.time(), "event": f"WY{index} " + ("wł." if value else "wył.")}
                if 0 <= now - then <= 2:
                    row.update(after=key, ms=round(1000 * (now - then)))
                self.events.append(row)

    def report(self, address=None):
        def selected(seq):
            return [r for r in seq if not address or r["id"] in (address, None)]
        return {"seconds": max(0, round(self.until - time.monotonic())), "started": self.started,
                "commands": {k: v for k, v in self.results.items() if not address or address == k}, "invalid": self.bad, "frames": selected(self.frames)[-500:],
                "failures": selected(self.failures),
                "events": selected(self.events), "last": {k: v for k, v in self.last.items() if not address or address == k},
                "metrics": {k: self.metrics(k) for k in self.stats if not address or address == k}}

    def command(self, operation, address=None):
        if operation == "start":
            self.start()
        elif operation == "stop":
            self.stop()
        elif operation != "report":
            raise ProtocolError("Nieznany tryb monitora")
        return self.report(address)
