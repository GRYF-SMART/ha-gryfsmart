"""One persistent connection and one request at a time, for TCP and RS-232."""

import asyncio
import logging
import re
from contextlib import suppress
from dataclasses import replace
from decimal import Decimal, InvalidOperation

from . import names as eeprom_names
from .const import BAUDRATE, DEFAULT_PORT, TIMEOUT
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
        self.store = StateStore({})
        self.reader = self.writer = self.reader_task = None
        self.pending = None
        self.lock = asyncio.Lock()
        self.control_lock = asyncio.Lock()
        self.sequence = 0
        self.details = set()
        self.gateway_mac = None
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
            state.pwm = None
            state.flags = None
            state.shutters.clear()
            state.temperatures.clear()
            state.thermostats.clear()
            state.configs.clear()
        self.details.clear()

    async def _read(self):
        framer = Framer()
        try:
            while data := await self.reader.read(1024):
                for line in framer.feed(data):
                    if self.service_receive is not None:
                        self.service_receive(line)
                        continue
                    change = self.store.apply(line)
                    if change:
                        address, events, details = change
                        self.details.update((address, channel) for channel in details)
                        if line.startswith("RolState="):
                            fields = line[9:].split(",")
                            self.details.discard((int(fields[0]), int(fields[1])))
                        for channel, event in events:
                            self.on_event(address, channel, event)
                        self.on_change()
                        if line.startswith("PWM=") and self.store.states[address].pwm[3]:
                            self._follow_pwm(address)
                    if self.pending:
                        future, predicate, address = self.pending
                        if not future.done():
                            if address is not None and (
                                line == f"RuleERROR={address}"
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

    async def request(self, command, predicate, *, timeout=TIMEOUT, mutation=False):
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
            self.pending = future, predicate, address
            try:
                async with asyncio.timeout(timeout):
                    self.writer.write((command + "\r").encode("ascii"))
                    await self.writer.drain()
                    return await future
            except (TimeoutError, OSError):
                # Never replay a mutation. Drop the stream so a delayed RuleOK
                # cannot acknowledge the next command after an uncertain write.
                if mutation:
                    await self.close()
                    self.on_change()
                raise
            finally:
                self.pending = None
                if not future.done():
                    future.cancel()

    async def identity(self):
        line = await self.request("AT+Find=0", lambda value: value.startswith("AT+Find="))
        module = find(line)
        if module is None:
            raise ProtocolError("No supported GRYFSMART module")
        if module.model == "ETH0606T":
            net = await self.request("AT+Net=1", lambda value: value.startswith("NET=1,MAC="))
            match = re.search(r"MAC=([0-9A-Fa-f:]{17})(?:,|$)", net)
            if not match:
                raise ProtocolError("Missing gateway MAC address")
            self.gateway_mac = match[1].lower()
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
        state = self.store.states[module.id]
        try:
            if verify:
                response = await self.request(
                    f"AT+Find={module.id}", lambda line: line.startswith(f"AT+Find={module.id},")
                )
                actual = find(response)
                if actual is None or actual.model != module.model:
                    raise ProtocolError("Module identity changed; rescan the network")
                module.firmware = actual.firmware
            state.online = True
            if module.mini:
                return
            if module.old:
                if int(module.firmware) >= 11:
                    await self.request(
                        f"AT+GetOut={module.id}",
                        lambda line: line.startswith((f"O={module.id},", f"o={module.id},"))
                        and self.store.apply(line) is not None,
                    )
                return
            await self.request(
                f"AT+GetInputs={module.id}",
                lambda line: (
                    line.startswith(f"I={module.id},") and self.store.apply(line) is not None
                ),
            )
            if module.outputs:
                await self.request(
                    f"AT+GetOut={module.id}",
                    lambda line: (
                        line.startswith((f"O={module.id},", f"o={module.id},"))
                        and self.store.apply(line) is not None
                    ),
                )
            if module.flags:
                await self.request(csv("GetFlags", module.id), lambda line: line.startswith(f"Flags={module.id},") and self.store.apply(line) is not None)
            if module.pwm:
                await self.read_pwm(module.id)
            for channel in range(1, module.shutters + 1):
                await self.read_shutter(module.id, channel)
            for channel in range(1, module.thermostats + 1):
                await self.read_thermostat_config(module.id, channel)
                await self.request(
                    csv("GetTemp", module.id, channel),
                    lambda line, ch=channel: (
                        line.startswith(f"THERM={module.id},{ch},")
                        and self.store.apply(line) is not None
                    ),
                )
            if module.model in ("R0808", "R0808-STM"):
                for channel in (1, 2):
                    try:
                        await self.request(
                            csv("ReadTemp", module.id, channel),
                            lambda line, ch=channel: (
                                line.startswith(f"T={module.id},{ch},")
                                and self.store.apply(line) is not None
                            ),
                        )
                    except (ProtocolError, TimeoutError):
                        # Missing DS18B20 is normal, never publish zero Celsius.
                        state.temperatures.pop(channel, None)
        except (ProtocolError, TimeoutError, OSError):
            state.online = False
            raise

    async def refresh(self):
        for module in self.modules.values():
            try:
                await self.read_module(module)
            except (ProtocolError, TimeoutError, OSError) as error:
                _LOGGER.debug("Read ID %s: %s", module.id, error)
                if not self.connected:
                    raise ConnectionLost(str(error)) from error
        self.on_change()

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
            if prefix != spec["reply"] or not (body == str(address) or body.startswith(f"{address},")):
                return False
            replies.append(line)
            return name != "ResetStats" or line.endswith(",END=1")

        async with self.control_lock:
            await self.request(command, receive, mutation=spec["mutation"], timeout=10)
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

    def _follow_pwm(self, address):
        if self.closing:
            return
        task = self.pwm_tasks.get(address)
        if task is None or task.done():
            self.pwm_tasks[address] = asyncio.create_task(
                self._watch_pwm(address), name=f"gryfsmart-pwm-{address}"
            )

    async def _watch_pwm(self, address):
        # Hardware owns the ramp; only read back its real intermediate levels.
        deadline = asyncio.get_running_loop().time() + 8
        try:
            while self.connected and asyncio.get_running_loop().time() < deadline:
                state = self.store.states[address].pwm
                if state is None or not state[3]:
                    break
                await asyncio.sleep(0.15)
                await self.read_pwm(address)
        except (OSError, TimeoutError, ProtocolError) as error:
            _LOGGER.debug("PWM progress read failed for ID %s: %s", address, error)
        finally:
            if self.pwm_tasks.get(address) is asyncio.current_task():
                self.pwm_tasks.pop(address, None)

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

    async def read_rule(self, address, number):
        from .rules import read_rule

        async with self.control_lock:
            module = self.modules[address]
            actual = find(
                await self.request(
                    f"AT+Find={address}", lambda s: s.startswith(f"AT+Find={address},")
                )
            )
            if actual is None or actual.model != module.model:
                raise ProtocolError("Tożsamość modułu uległa zmianie")
            return await read_rule(self, module, number)

    async def write_rule(self, address, number, desired, baseline):
        from .rules import read_rule, validate, write_plan

        async with self.control_lock:
            module = self.modules[address]
            desired = validate(module, number, desired, self.modules)
            actual = find(
                await self.request(
                    f"AT+Find={address}", lambda s: s.startswith(f"AT+Find={address},")
                )
            )
            if actual is None or actual.model != module.model:
                raise ProtocolError("Tożsamość modułu uległa zmianie")
            if await read_rule(self, module, number) != baseline:
                raise ProtocolError(
                    "Reguła zmieniła się od odczytu. Odczytaj ją ponownie; niczego nie zapisano."
                )
            commands = write_plan(module, number, desired)
            for command in commands[:-1]:
                await self.request(command, lambda s: s == f"RuleOK={address}", mutation=True)
            disabled = dict(desired, enabled=0)
            if await read_rule(self, module, number) != disabled:
                raise ProtocolError(
                    "Odczyt kontrolny różni się od planu. Reguła pozostaje wyłączona; EEPROM nie zapisano."
                )
            await self.request(commands[-1], lambda s: s == f"RuleOK={address}", mutation=True)
            if await read_rule(self, module, number) != desired:
                raise ProtocolError(
                    "Nie potwierdzono stanu reguły. EEPROM nie zapisano; odczytaj moduł ponownie."
                )
            await self.request(
                csv("SaveConfig", address),
                lambda s: s == f"SaveOK={address}",
                timeout=20,
                mutation=True,
            )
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
