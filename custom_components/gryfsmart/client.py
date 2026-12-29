"""One persistent connection and one request at a time, for TCP and RS-232."""

import asyncio
import logging
import re
import time
from collections import defaultdict
from contextlib import suppress
from dataclasses import replace
from decimal import Decimal, InvalidOperation

from . import names as eeprom_names
from . import polling
from .const import BAUDRATE, DEFAULT_PORT, TIMEOUT
from .monitor import TX, Attempts, Monitor
from .protocol import Framer, ProtocolError, StateStore, chain, csv, find

_LOGGER = logging.getLogger(__name__)


class ConnectionLost(ProtocolError):
    """The underlying stream is unavailable."""


class ServiceBusy(ProtocolError):
    """GRYFEXPERT currently owns the connection."""


class GryfClient:
    def __init__(self, settings, on_change=None, on_event=None):
        self.settings = settings
        self.on_change = on_change or (lambda: None)
        self.on_event = on_event or (lambda address, channel, event: None)
        self.modules = {}
        self.health = defaultdict(polling.Health)
        self.monitor = Monitor()
        self.backup_rule = None
        self.store = StateStore({})
        self.reader = self.writer = self.reader_task = None
        self.pending = None
        self.lock = asyncio.Lock()
        self.control_lock = asyncio.Lock()
        self.sequence = 0
        self.details = set()
        self.gateway_mac = None
        self.verify_gateway = None
        self.pwm_tasks = {}
        self.closing = False
        self.service_active = False
        self.recovery_pending = False
        self.service_receive = None

    @property
    def connected(self):
        return (
            self.writer is not None
            and not self.writer.is_closing()
            and self.reader_task is not None
            and not self.reader_task.done()
        )

    async def connect(self):
        await self.close()
        self.closing = False
        try:
            async with asyncio.timeout(5):
                if self.settings["connection"] == "ethernet":
                    self.reader, self.writer = await asyncio.open_connection(
                        self.settings["host"], self.settings.get("port", DEFAULT_PORT)
                    )
                else:
                    # Import/open in an executor: the serial driver and OS open can block.
                    import serial
                    from serial_asyncio_fast import connection_for_serial

                    def open_serial():
                        port = serial.Serial(
                            baudrate=BAUDRATE,
                            bytesize=8,
                            parity="N",
                            stopbits=1,
                            timeout=0,
                            write_timeout=0,
                            xonxoff=False,
                            rtscts=False,
                            dsrdtr=False,
                            exclusive=True,
                        )
                        port.port = self.settings["device"]
                        port.dtr = port.rts = False
                        port.open()
                        return port

                    port = await asyncio.to_thread(open_serial)
                    try:
                        loop = asyncio.get_running_loop()
                        self.reader = asyncio.StreamReader()
                        protocol = asyncio.StreamReaderProtocol(self.reader)
                        transport, _ = await connection_for_serial(loop, lambda: protocol, port)
                        self.writer = asyncio.StreamWriter(transport, protocol, self.reader, loop)
                    except BaseException:
                        await asyncio.to_thread(port.close)
                        raise
                self.reader_task = asyncio.create_task(self._read(), name="gryfsmart-reader")
                self.writer.write(b"\r")
                await self.writer.drain()
        except (OSError, TimeoutError) as error:
            await self.close()
            raise ConnectionLost(str(error)) from error

    async def close(self):
        self.closing = True
        tasks = tuple(self.pwm_tasks.values())
        self.pwm_tasks.clear()
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        if self.reader_task:
            self.reader_task.cancel()
            with suppress(asyncio.CancelledError):
                await self.reader_task
            self.reader_task = None
        if self.writer:
            self.writer.close()
            with suppress(OSError, TimeoutError, NotImplementedError):
                await asyncio.wait_for(self.writer.wait_closed(), 1)
        self.reader = self.writer = None
        for state in self.store.states.values():
            state.online = False
            # Reconnect does not turn initial snapshots into contact events.
            state.inputs = state.outputs = None
            state.led.clear()
            state.pwm = None
            state.flags = None
            state.shutters.clear()
            state.temperatures.clear()
            state.thermostats.clear()
            state.configs.clear()
        self.details.clear()

    async def _read(self):
        framer = Framer()
        self.monitor.tail.clear()
        self.monitor.last_key.clear()
        try:
            while data := await self.reader.read(1024):
                if self.service_receive is None and not self.service_active and not self.recovery_pending:
                    self.monitor.receive(data)
                else:
                    self.monitor.tail.clear()
                    self.monitor.last_key.clear()
                for line in framer.feed(data):
                    if self.service_receive is not None:
                        self.service_receive(line)
                        continue
                    if line.startswith("IOERROR="):
                        polling.io_report(self, line)
                        continue
                    match = re.match(r"[oO]=(\d{1,2}),", line)
                    prior = self.store.states.get(int(match[1])) if match else None
                    previous = prior.outputs if prior else None
                    change = self.store.apply(line)
                    if change:
                        address, events, details = change
                        if not self.service_active and not self.recovery_pending:
                            self.monitor.observe(address, events, previous, self.store.states[address].outputs)
                        health = self.health[address]
                        health.success()
                        for query in tuple(health.failed):
                            if query.matches(line, address):
                                health.failed.discard(query)
                        self.details.update((address, channel) for channel in details)
                        if line.startswith("RolState="):
                            fields = line[9:].split(",")
                            self.details.discard((int(fields[0]), int(fields[1])))
                        for channel, event in events:
                            self.on_event(address, channel, event)
                        self.on_change()
                        if line.startswith("PWM="):
                            state = self.store.states[address]
                            channel = int(line.split(",")[1]) if state.led else None
                            sample = state.led[channel] if channel else state.pwm
                            if sample[3]:
                                self._follow_pwm(address, channel)
                    if self.pending:
                        future, predicate, address = self.pending
                        if not future.done():
                            if address is not None and (
                                line == f"RuleERROR={address}"
                                or line == f"SaveERROR={address}"
                                or line == f"PWMERROR={address}"
                                or line.startswith(f"PWMERROR={address},")
                                or line == "ERROR=SERVICE_BUSY"
                            ):
                                future.set_exception(ProtocolError(line))
                            elif predicate(line):
                                future.set_result(line)
        except (OSError, ValueError) as error:
            _LOGGER.debug("GRYFSMART stream ended: %s", error)
        finally:
            if self.pending and not self.pending[0].done():
                self.pending[0].set_exception(ConnectionLost("GRYFSMART connection closed"))
            for state in self.store.states.values():
                state.online = False
            self.on_change()

    async def request(self, command, predicate, *, timeout=TIMEOUT, mutation=False, tracked=False, attempts=None):
        match = re.match(r"AT\+\w+=(\d{1,2})(?:,|$)", command)
        address = int(match[1]) if match else None
        if tracked or command.startswith("AT+Discovery=") or address not in self.modules:
            return await self._request(command, predicate, timeout, mutation)
        with self.monitor.track(address, command, attempts):
            return await self._request(command, predicate, timeout, mutation)

    async def _request(self, command, predicate, timeout, mutation):
        if not command.startswith("AT+") or any(c in command for c in "\r\n") or len(command) > 199:
            raise ProtocolError("Invalid command")
        if self.service_active or self.recovery_pending:
            raise ServiceBusy("Sesja serwisowa GRYFEXPERT jest aktywna")
        async with self.lock:
            if self.service_active or self.recovery_pending:
                raise ServiceBusy("Sesja serwisowa GRYFEXPERT jest aktywna")
            if not self.connected:
                raise ConnectionLost("GRYFSMART disconnected")
            future = asyncio.get_running_loop().create_future()
            address = re.search(r"=(\d+)", command)
            address = (
                int(address[1]) if address and not command.startswith("AT+Discovery=") else None
            )
            if mutation and address in self.store.states and self.store.states[address].mismatch:
                raise ProtocolError("Wykryto inny moduł. Sprawdź adres po pozycji przed zapisem.")
            self.pending = future, predicate, address
            try:
                started = time.monotonic()
                success = False
                if address in self.modules and TX.fullmatch(command):
                    self.monitor.record(address, "TX", (command + "\r").encode())
                async with asyncio.timeout(timeout):
                    self.writer.write((command + "\r").encode("ascii"))
                    await self.writer.drain()
                    try:
                        result = await future
                    except ProtocolError as error:
                        # An unconnected Mini probe returns a valid negative reply.
                        success = (
                            command.startswith("AT+ReadTemp=") and address in self.modules
                            and self.modules[address].mini_io and str(error) == f"RuleERROR={address}"
                        )
                        raise
                    success = True
                    if address in self.modules:
                        self.health[address].success(time.monotonic() - started)
                    return result
            except (TimeoutError, OSError):
                # Never replay a mutation. Drop the stream so a delayed RuleOK
                # cannot acknowledge the next command after an uncertain write.
                if mutation:
                    await self.close()
                    self.on_change()
                raise
            finally:
                self.monitor.complete(address, command, started, success)
                self.pending = None
                if not future.done():
                    future.cancel()

    async def identity(self):
        line = await self.request("AT+Find=0", lambda value: value.startswith("AT+Find="))
        module = find(line)
        if module is None:
            raise ProtocolError("No supported GRYFSMART module")
        self.gateway_mac = None
        if module.model == "ETH0606T":
            net = await self.request("AT+Net=1", lambda value: value.startswith("NET=1,MAC="))
            match = re.search(r"MAC=([0-9A-Fa-f:]{17})(?:,|$)", net)
            if not match:
                raise ProtocolError("Missing gateway MAC address")
            self.gateway_mac = match[1].lower()
        if self.verify_gateway:
            await self.verify_gateway(self, module)
        return module

    async def discover(self):
        direct = await self.identity()
        found = {direct.id: direct}
        start = 0
        maximum = 34 if direct.gateway else 35
        for hop in range(start, maximum):
            self.sequence = self.sequence % 65535 + 1
            sequence = f"{self.sequence:X}"
            try:
                line = await self.request(
                    f"AT+Discovery={hop:X},{sequence}",
                    lambda value, seq=sequence: value.startswith(f"Chain={seq},"),
                )
            except TimeoutError:
                # End the scan on the first missing response, at two seconds.
                break
            module = chain(line, sequence, hop + 1)
            if module.mini_io:
                raise ProtocolError("ETH-Mini-0404T może występować tylko na początku gałęzi")
            if module.id in found:
                if (
                    hop == 0
                    and not direct.gateway
                    and (module.model, module.firmware, module.id)
                    == (direct.model, direct.firmware, direct.id)
                ):
                    found[module.id] = module
                    continue
                raise ProtocolError(
                    f"Duplicate module ID {module.id}; assign unique IDs before connecting HA"
                )
            found[module.id] = module
        self.modules = found
        self.health.clear()
        self.store = StateStore(found)
        return found

    async def read_names(self):
        """Load one snapshot per module; unsupported firmware keeps generic names."""
        errors = []
        for module in self.modules.values():
            if not eeprom_names.supported(module):
                continue
            labels = {}
            try:
                for slot, key in enumerate(eeprom_names.keys(module)):
                    line = await self.request(
                        f"AT+NameGet={module.id},{slot}",
                        lambda value, address=module.id, index=slot: value.startswith((f"Name={address},{index},", f"NameERROR={address},{index},")),
                    )
                    if line.startswith("NameERROR="):
                        raise ProtocolError(line)
                    labels[key] = eeprom_names.parse(line, module.id, slot)
            except (TimeoutError, ProtocolError) as error:
                _LOGGER.warning("EEPROM names for %s ID %s unavailable; keeping previous/default labels: %s", module.model, module.id, error)
                errors.append(f"{module.model} ID {module.id}: {error}")
                continue
            module.names = labels
        self.on_change()
        return errors

    async def read_module(self, module, *, verify=True):
        await polling.poll(self, [module], verify)

    async def refresh(self):
        await polling.poll(self, list(self.modules.values()))

    async def flag(self, address, channel, action):
        if not self.modules[address].flags or not 1 <= channel <= 8 or action not in (1, 2, 3):
            raise ProtocolError("Nieprawidłowa akcja flagi")
        async with self.control_lock:
            await self.request(csv("SetFlag", address, channel, action), lambda line: line == f"RuleOK={address}", mutation=True)
            await self.request(csv("GetFlags", address), lambda line: line.startswith(f"Flags={address},") and self.store.apply(line) is not None)

    async def protocol_command(self, address, name, parameters):
        from .commands import build

        module = self.modules.get(address)
        if module is None:
            raise ProtocolError("Nieznany moduł")
        command, spec = build(module, name, parameters)
        replies = []

        def receive(line):
            prefix, _, body = line.partition("=")
            if "ERROR" in prefix and (body == str(address) or body.startswith(f"{address},") or prefix == "BoardERROR"):
                replies.append(line)
                return True
            accepted = {"GetOut": ("O", "o"), "Info": ("INFO", "ID")}.get(name, (spec["reply"],))
            if prefix not in accepted or not (body == str(address) or body.startswith(f"{address},")):
                return False
            if name == "Find" and not re.fullmatch(r"AT\+Find=\d+,\d+,[A-Za-z0-9-]+", line):
                return False
            if name == "ReadTemp" and (
                not body.startswith(f"{address},{parameters[0]},") or self.store.apply(line) is None
            ):
                return False
            if name == "GetOut" and self.store.apply(line) is None:
                return False
            if name == "Info" and prefix == "ID" and (
                not body.startswith(f"{address},FW=") or f",MODEL={module.model}," not in body
            ):
                return False
            replies.append(line)
            return name != "ResetStats" or line.endswith(",END=1")

        async with self.control_lock:
            delays = (0, 0.08, 0.12) if name == "Find" and not spec["mutation"] else (0,)
            attempts = Attempts()
            for index, pause in enumerate(delays):
                if pause:
                    await asyncio.sleep(pause)
                try:
                    await self.request(command, receive, mutation=spec["mutation"], attempts=attempts,
                                       timeout=TIMEOUT if len(delays) > 1 else 10)
                    break
                except TimeoutError as error:
                    self.health[address].error(command, "brak odpowiedzi")
                    if index + 1 == len(delays):
                        reason = "brak odpowiedzi po 3 próbach" if index else "brak potwierdzenia po 10 s"
                        raise ProtocolError(f"ID {address} · {name} · {reason}") from error
            if any("ERROR" in line.partition("=")[0] for line in replies):
                raise ProtocolError(replies[-1])
            if name == "SetFlag":
                await self.request(csv("GetFlags", address), lambda line: line.startswith(f"Flags={address},") and self.store.apply(line) is not None)
        return {"command": command, "replies": replies}

    async def read_shutter(self, address, channel):
        await self.request(
            csv("GetRolState", address, channel),
            lambda line: (
                line.startswith(f"RolState={address},{channel},")
                and self.store.apply(line) is not None
            ),
        )

    async def read_thermostat_config(self, address, channel):
        await self.request(
            csv("GetTempCfg", address, channel),
            lambda line: (
                line.startswith(f"TEMP={address},{channel},") and self.store.apply(line) is not None
            ),
        )
        return self.store.states[address].configs[channel]

    def _follow_pwm(self, address, channel=None):
        if self.closing:
            return
        key = (address, channel) if channel else address
        task = self.pwm_tasks.get(key)
        if task is None or task.done():
            self.pwm_tasks[key] = asyncio.create_task(
                self._watch_pwm(address, channel, key), name=f"gryfsmart-pwm-{key}"
            )

    async def _watch_pwm(self, address, channel, key):
        # Hardware owns the ramp; only read back its real intermediate levels.
        deadline = asyncio.get_running_loop().time() + 8
        try:
            while self.connected and asyncio.get_running_loop().time() < deadline:
                module_state = self.store.states[address]
                state = module_state.led.get(channel) if channel else module_state.pwm
                if state is None or not state[3]:
                    break
                await asyncio.sleep(0.25 if channel else 0.15)
                if channel:
                    await self.read_led(address, channel)
                else:
                    await self.read_pwm(address)
        except (OSError, TimeoutError, ProtocolError) as error:
            _LOGGER.debug("PWM progress read failed for ID %s: %s", address, error)
        finally:
            if self.pwm_tasks.get(key) is asyncio.current_task():
                self.pwm_tasks.pop(key, None)

    async def read_led(self, address, channel):
        if type(channel) is not int or not 1 <= channel <= self.modules[address].led_channels:
            raise ProtocolError("Nieprawidłowy kanał LED")
        await self.request(
            f"AT+GetPWM={address},{channel}",
            lambda line: line.startswith(f"PWM={address},{channel},")
            and self.store.apply(line) is not None,
        )

    async def led(self, address, first, levels, ticks=0):
        """One channel (None restores memory), a CCT pair or the first RGBW quartet."""
        if (not self.modules[address].led_channels or type(first) is not int
                or not 1 <= first <= 12 or type(ticks) is not int or not 0 <= ticks <= 50
                or not isinstance(levels, (list, tuple)) or len(levels) not in (1, 2, 4)):
            raise ProtocolError("Nieprawidłowy kanał lub rampa LED")
        count = len(levels)
        restore = count == 1 and levels[0] is None
        if not restore and any(type(v) is not int or not 0 <= v <= 100 for v in levels):
            raise ProtocolError("Poziomy LED muszą mieścić się w zakresie 0-100%")
        if count == 1:
            action = 1 if restore else 4 if levels[0] else 2
            command = csv("PWM", address, first, action, levels[0] or 0, ticks)
        else:
            if (count == 2 and (first % 2 == 0 or sum(levels) > 100)) or (count == 4 and first != 1):
                raise ProtocolError("Nieprawidłowa grupa LED")
            command = csv("PWMGroup", address, first, count, ticks, *levels)
        async with self.control_lock:
            await self.request(command, lambda line: line == f"RuleOK={address}", mutation=True)
            for channel in range(first, first + count):
                await self.read_led(address, channel)

    async def read_pwm(self, address):
        if not self.modules[address].pwm:
            raise ProtocolError("This module has no PWM output")
        await self.request(
            f"AT+GetPWM={address}",
            lambda line: line.startswith(f"PWM={address},") and self.store.apply(line) is not None,
        )

    async def pwm(self, address, percent):
        if (
            not self.modules[address].pwm
            or not isinstance(percent, (int, float))
            or not 0 <= percent <= 100
            or percent != int(percent)
        ):
            raise ProtocolError("PWM requires R0806T and an integer percentage 0..100")
        async with self.control_lock:
            await self.request(
                csv("PWM", address, 4, int(percent), 15),
                lambda line: line == f"RuleOK={address}",
                mutation=True,
            )
            await self.read_pwm(address)

    async def pulse(self, address, channel, duration):
        module = self.modules[address]
        try:
            ticks = Decimal(str(duration)) * 10
            valid = ticks.is_finite() and 1 <= ticks <= 600 and ticks == ticks.to_integral_value()
        except InvalidOperation:
            valid = False
        if not valid or not 1 <= channel <= module.outputs:
            raise ProtocolError("Impuls wymaga wyjścia przekaźnikowego i czasu 0,1-60 s co 0,1 s")
        async with self.control_lock:
            # Firmware owns the timer. Never retry a mutation or emulate OFF in HA.
            await self.request(
                f"AT+Pulse={address},{channel},{int(ticks)},0",
                lambda line: line == f"RuleOK={address}", mutation=True,
            )

    async def relay(self, address, channel, enabled):
        module = self.modules[address]
        if not 1 <= channel <= module.outputs:
            raise ProtocolError("Invalid relay channel")
        actions = [0] * module.outputs
        actions[channel - 1] = 1 if enabled else 2
        command = f"AT+SetOut={address}," + ",".join(map(str, actions))
        async with self.control_lock:
            await self.request(command, lambda line: line == f"RuleOK={address}", mutation=True)
            if not module.old or int(module.firmware) >= 11:
                await self.request(
                    f"AT+GetOut={address}",
                    lambda line: (
                        line.startswith((f"O={address},", f"o={address},"))
                        and self.store.apply(line) is not None
                    ),
                )

    async def shutter(self, address, channel, action, position=0):
        valid = (
            (action in (1, 2, 3, 4, 5, 6, 9) and position == 0)
            or (action == 7 and 0 <= position <= 100)
            or (action in (8, 10) and 1 <= position <= 255)
        )
        if (
            not self.modules[address].shutters
            or (self.modules[address].old_shutter and (
                action not in (1, 2, 3, 4, 5, 6, 9) or position != 0
                or (action in (5, 6) and int(self.modules[address].firmware) < 2)
            ))
            or channel not in range(1, 5)
            or not valid
        ):
            raise ProtocolError("Invalid shutter action")
        async with self.control_lock:
            await self.request(
                csv("RolAct", address, channel, action, position),
                lambda line: line == f"RuleOK={address}",
                mutation=True,
            )
            await self.read_shutter(address, channel)

    async def thermostat(self, address, channel, **changes):
        if not self.modules[address].thermostats or channel not in (1, 2):
            raise ProtocolError("Invalid thermostat channel")
        if changes.get("mode") == 2:
            target = self.modules[address]
            if not target.forced_thermostat_on:
                raise ProtocolError("Tryb ON wymaga firmware 32 lub nowszego w regulatorze")
            if any(m.thermostats and not m.transparent and not m.forced_thermostat_on
                   and (not target.position or not m.position or m.position < target.position)
                   for m in self.modules.values()):
                raise ProtocolError("Zaktualizuj R0806T/R0808 po drodze do regulatora do firmware 32")
        async with self.control_lock:
            # Read before every write; preserve source, hysteresis and outputs.
            cfg = await self.read_thermostat_config(address, channel)
            desired = replace(cfg, **changes)
            if desired.hysteresis == 0:
                target = self.modules[address]
                if not target.zero_hysteresis or any(m.thermostats and not m.transparent and not m.zero_hysteresis
                       and (not target.position or not m.position or m.position < target.position)
                       for m in self.modules.values()):
                    raise ProtocolError("Histereza 0 wymaga firmware 33 w regulatorze i R0806T/R0808 po drodze do niego")
            command = desired.command(address, channel)
            await self.request(command, lambda line: line == f"RuleOK={address}", mutation=True)
            actual = await self.read_thermostat_config(address, channel)
            if actual != desired:
                raise ProtocolError("Thermostat readback differs from requested settings")
            await self.request(
                csv("GetTemp", address, channel),
                lambda line: (
                    line.startswith(f"THERM={address},{channel},")
                    and self.store.apply(line) is not None
                ),
            )

    async def _rule_identity(self, module, *, reading):
        """Discovery can corroborate an address for reads only, never for writes."""
        address = module.id
        state = self.store.states[address]
        if state.mismatch:
            raise ProtocolError("Sprawdź adres po pozycji. Tożsamość modułu uległa zmianie.")
        attempts = Attempts()
        for delay in (0, 0.08, 0.12):
            if delay:
                await asyncio.sleep(delay)
            try:
                with self.monitor.track(address, f"AT+Find={address}", attempts):
                    line = await self.request(
                        f"AT+Find={address}", lambda s: s.startswith(f"AT+Find={address},"),
                        timeout=TIMEOUT, tracked=True,
                    )
                    actual = find(line)
                    if actual is None or actual.id != address or actual.model != module.model:
                        raise ProtocolError("Tożsamość modułu uległa zmianie")
            except TimeoutError:
                self.health[address].error(f"AT+Find={address}", "brak odpowiedzi")
                continue
            return
        if reading and module.position:
            from .service_tools import position

            try:
                await position(self, module)
            except TimeoutError as error:
                raise ProtocolError(f"ID {address} · brak potwierdzenia Find i Discovery") from error
            if not state.mismatch:
                return
            raise ProtocolError("Pozycja wskazuje inny moduł. Odczyt reguły zablokowany.")
        raise ProtocolError(f"ID {address} · brak odpowiedzi Find po 3 próbach. Niczego nie zapisano.")

    async def read_rule(self, address, number):
        from .rules import read_rule

        async with self.control_lock:
            module = self.modules[address]
            await self._rule_identity(module, reading=True)
            return await read_rule(self, module, number)

    async def write_rule(self, address, number, desired, baseline):
        from .rules import read_rule, validate, write_plan

        async with self.control_lock:
            module = self.modules[address]
            desired = validate(module, number, desired, self.modules)
            await self._rule_identity(module, reading=False)
            if await read_rule(self, module, number) != baseline:
                raise ProtocolError(
                    "Reguła zmieniła się od odczytu. Odczytaj ją ponownie; niczego nie zapisano."
                )
            if desired == baseline:
                return desired
            if self.backup_rule:
                await self.backup_rule(module, number, baseline)
            commands = write_plan(module, number, desired, baseline)
            for command in commands[:-1]:
                await self.request(command, lambda s: s == f"RuleOK={address}", mutation=True)
            disabled = dict(desired, enabled=0)
            if await read_rule(self, module, number) != disabled:
                raise ProtocolError(
                    "Odczyt kontrolny różni się od planu. Reguła pozostaje wyłączona; nie utrwalono konfiguracji."
                )
            await self.request(commands[-1], lambda s: s == f"RuleOK={address}", mutation=True)
            if await read_rule(self, module, number) != desired:
                raise ProtocolError(
                    "Nie potwierdzono stanu reguły. nie utrwalono konfiguracji; odczytaj moduł ponownie."
                )
            await self.request(
                csv("SaveConfig", address),
                lambda s: s == f"SaveOK={address}",
                timeout=20,
                mutation=True,
            )
            if await read_rule(self, module, number) != desired:
                raise ProtocolError("SaveOK odebrano, ale ponowny odczyt reguły wykazał różnice.")
            return desired

    async def save(self, address):
        if self.modules[address].old or self.modules[address].mini:
            raise ProtocolError("This integration does not edit OLD configuration")
        async with self.control_lock:
            await self.request(
                csv("SaveConfig", address),
                lambda line: line == f"SaveOK={address}",
                timeout=20,
                mutation=True,
            )
