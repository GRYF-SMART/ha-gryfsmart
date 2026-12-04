"""Verified public firmware downloads and background CHAIN1 updates from HA."""

import asyncio
import hashlib
import json
import re
import secrets
import time
import zlib
from contextlib import suppress

from .flash import LIMITS
from .protocol import ProtocolError, crc16

REPOSITORY = "GRYF-SMART/gryfsmart-firmware"
MCUS = {"R0806T": "ATmega1284P", "R0808": "ATmega2560", "S0804": "ATmega1284P",
        "R0806T-OLD": "ATmega644P", "S0804-OLD": "ATmega644PA"}
BOOTS = {"R0806T": {"v11-chain1", "v13-chain1-jtag-off"},
         "R0808": {"v11-chain1", "v13-chain1-jtag-off"},
         "S0804": {"v11-chain1", "v12-chain1-led-on", "v13-chain1-jtag-off"},
         "R0806T-OLD": {"v12-old644p", "v13-old644p", "v14-old644p", "v15-old644p"},
         "S0804-OLD": {"v1-s0804-old"}}


def parse_hex(text, model):
    if model not in LIMITS or len(text) > 1048576:
        raise ProtocolError("Nieprawidłowy model lub rozmiar HEX")
    image = bytearray(b"\xff" * LIMITS[model])
    used = bytearray(len(image))
    offset, count, eof, reset = 0, 0, False, False
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if eof or not re.fullmatch(r":[0-9a-fA-F]+", line) or len(line) < 11 or len(line) % 2 != 1:
            raise ProtocolError("Błędny format HEX")
        record = bytes.fromhex(line[1:])
        size, address, kind = record[0], int.from_bytes(record[1:3], "big"), record[3]
        if len(record) != size + 5 or sum(record) % 256:
            raise ProtocolError("Błędna suma kontrolna HEX")
        if kind == 0:
            at = offset + address
            if at + size > len(image) or any(used[at:at + size]):
                raise ProtocolError("HEX narusza obszar bootloadera lub zawiera nakładające się rekordy")
            image[at:at + size] = record[4:4 + size]
            used[at:at + size] = b"\x01" * size
            count += size
            reset |= at == 0 and size >= 2 and record[4:6] != b"\xff\xff"
        elif kind == 1 and size == 0 and address == 0:
            eof = True
        elif kind in (2, 4) and size == 2 and address == 0:
            offset = int.from_bytes(record[4:6], "big") * (16 if kind == 2 else 65536)
        elif kind not in (3, 5) or size != 4 or address != 0:
            raise ProtocolError("Nieobsługiwany rekord HEX")
    identity = f",MODEL={model},MCU={MCUS[model]},".encode("ascii")
    if not eof or not reset or not count or identity not in image:
        raise ProtocolError("HEX nie zawiera aplikacji, RESET lub właściwego modelu i MCU")
    return bytes(image)


class FlashWire:
    """Use the same exclusive bridge and interlock as the desktop configurator."""

    def __init__(self):
        self.reader = self.writer = self.heartbeat = None
        self.sequence = 0

    async def open(self, bridge):
        port = bridge.local_server.sockets[0].getsockname()[1]
        self.reader, self.writer = await asyncio.open_connection("127.0.0.1", port, limit=1102)
        hello = f"GRYFHA/1 HELLO {bridge.local_key} HA-LOCAL"
        await self.send(hello)
        if await self.line(15) != hello.replace(" HELLO ", " READY "):
            raise ProtocolError("Port zajmuje inna sesja serwisowa. Zaczekaj i spróbuj ponownie")
        self.heartbeat = asyncio.create_task(self.ping(), name="gryfsmart-flash-heartbeat")

    async def send(self, line):
        self.writer.write((line + "\r").encode("ascii"))
        async with asyncio.timeout(3):
            await self.writer.drain()

    async def line(self, timeout=8):
        async with asyncio.timeout(timeout):
            try:
                return (await self.reader.readuntil(b"\r"))[:-1].decode("ascii")
            except (asyncio.IncompleteReadError, asyncio.LimitOverrunError) as error:
                raise ProtocolError("Utracono sesję aktualizacji. Ponów zapis tego samego modułu") from error

    async def ping(self):
        while True:
            await asyncio.sleep(2)
            await self.send("PING")

    def next_sequence(self):
        self.sequence = self.sequence % 65535 + 1
        return f"{self.sequence:X}"

    async def request(self, frame, predicate, timeout=3):
        async with asyncio.timeout(timeout):
            await self.send(frame)
            while True:
                line = await self.line()
                if line.startswith("ERROR "):
                    raise ProtocolError(line[6:])
                if predicate(line):
                    return line

    async def control(self, command):
        sequence = self.next_sequence()
        prefix = f"CTRL {int(sequence, 16)} "
        reply = await self.request(prefix + command, lambda line: line.startswith(prefix))
        if not reply.startswith(prefix + "OK "):
            raise ProtocolError("HA nie potwierdził zapisu blokady lub zakończenia Flash")
        return reply[len(prefix) + 3:]

    async def chain(self, hops, operation=None, address=0, data=""):
        sequence = self.next_sequence()
        if operation is None:
            command = f"AT+Discovery={hops:X},{sequence}"
        else:
            body = f"{hops:X},{sequence},{operation},{address:X},{data}"
            command = f"AT+Chain={body}*{crc16(body):04X}"

        def matches(line):
            return (line.startswith(f"RX Chain={sequence},") and "*" in line
                    and re.fullmatch(r"[0-9A-Fa-f]{4}", line.rsplit("*", 1)[1])
                    and crc16(line[9:line.rfind("*")]) == int(line.rsplit("*", 1)[1], 16))

        reply = await self.request("TX " + command, matches, 15 if operation == "C" else 3)
        fields = reply[9:reply.rfind("*")].split(",", 2)
        if len(fields) != 3 or fields[1] != "OK":
            raise ProtocolError("Bootloader odrzucił operację " + str(operation))
        return fields[2]

    async def close(self):
        if self.heartbeat:
            self.heartbeat.cancel()
            await asyncio.gather(self.heartbeat, return_exceptions=True)
        if self.writer:
            with suppress(OSError, TimeoutError):
                await self.send("BYE")
            self.writer.close()
            with suppress(OSError, TimeoutError):
                await asyncio.wait_for(self.writer.wait_closed(), 1)


async def update_image(wire, image, model, address, pending, progress, expected_version=None, known_last_hop=0):
    nodes = {}
    if pending:
        hop, expected_model, expected_id = pending.split(",")
        if (expected_model, int(expected_id)) != (model, address):
            raise ProtocolError("Najpierw dokończ aktualizację poprzedniego modułu")
        target = int(hop, 16)
        nodes[target] = (await wire.chain(target)).split(";")
    else:
        for hop in range(35):
            try:
                nodes[hop] = (await wire.chain(hop)).split(";")
            except TimeoutError:
                break
        matches = [hop for hop, node in nodes.items() if len(node) == 9
                   and node[0] == model and node[2] == str(address) and node[3] == "APP"]
        if len(matches) != 1:
            raise ProtocolError("Nie potwierdzono jednej pozycji i tożsamości modułu")
        target = matches[0]
    before = nodes[target]
    if len(before) != 9 or before[0] != model or before[4] != MCUS[model] or before[8] != "CHAIN1":
        raise ProtocolError("Niezgodny model, MCU lub protokół modułu")
    if before[3] == "APP" and before[2] != str(address):
        raise ProtocolError("Adres modułu zmienił się")
    if before[3] not in ("APP", "BOOT"):
        raise ProtocolError("Nieznany tryb modułu")
    if before[3] == "APP" and expected_version and not pending and int(before[1]) >= int(expected_version):
        raise ProtocolError("Moduł ma już aktualne lub nowsze oprogramowanie")
    if before[3] == "BOOT" and (before[2] != "0" or before[5] not in BOOTS[model]):
        raise ProtocolError("Niezgodny bootloader. Wymagana instalacja właściwego CHAIN1 przez ISP")
    anchor = None
    if model in ("S0804-OLD", "R0806T-OLD"):
        seen_hop = target
        for hop in range(target + 1, 35):
            try:
                node = nodes.get(hop) or (await wire.chain(hop)).split(";")
            except TimeoutError:
                break
            if len(node) != 9 or node[8] != "CHAIN1":
                raise ProtocolError("Nie potwierdzono dalszych modułów do wyciszenia raportów")
            seen_hop = hop
            if node[3] == "APP" and node[0] in ("R0806T", "R0808", "S0804", "S0804-OLD", "R0808-STM"):
                anchor = hop
        if seen_hop < known_last_hop:
            raise ProtocolError("Nie potwierdzono wszystkich znanych modułów za celem aktualizacji")
    await wire.control(f"BEGIN {target:X},{model},{address}")
    touched = 0

    async def command(op, at=0, data=""):
        nonlocal touched
        if anchor is not None and (time.monotonic() - touched >= 0.5 or op in ("C", "X")):
            touched = time.monotonic()
            if not re.fullmatch(r"[0-9A-Fa-f]{2}", await wire.chain(anchor, "E", 0, "1")):
                raise ProtocolError("Nie potwierdzono wyciszenia raportów dalszych modułów")
        return await wire.chain(target, op, at, data)

    async def retry(op, at=0, data=""):
        for attempt in range(3):
            try:
                return await command(op, at, data)
            except TimeoutError:
                if attempt == 2:
                    raise
                await asyncio.sleep(0.1 + attempt * 0.137)

    progress(0, "Potwierdzanie bootloadera. Wyjścia modułu zostaną wyłączone")
    if before[3] == "APP":
        with suppress(TimeoutError):
            await command("B")
        await asyncio.sleep(0.3)
    boot = (await wire.chain(target)).split(";")
    if (len(boot) != 9 or boot[0] != model or boot[2] != "0" or boot[3] != "BOOT"
            or boot[4] != MCUS[model] or boot[5] not in BOOTS[model] or boot[8] != "CHAIN1"):
        raise ProtocolError("Nie potwierdzono właściwego bootloadera CHAIN1. Flash pozostaje zablokowany")
    await retry("B", len(image), f"{zlib.crc32(image):08X}")
    for at in range(0, len(image), 256):
        await retry("Z", at)
        for offset in range(0, 256, 32):
            await retry("D", offset, image[at + offset:at + offset + 32].hex().upper())
        for attempt in range(3):
            try:
                await command("W", at)
                break
            except TimeoutError:
                page = bytearray()
                for offset in range(0, 256, 32):
                    text = await retry("R", at + offset, "20")
                    if not re.fullmatch(r"[0-9A-Fa-f]{64}", text):
                        raise ProtocolError("Nieprawidłowy odczyt kontrolny strony Flash") from None
                    page.extend(bytes.fromhex(text))
                if page == image[at:at + 256]:
                    break
                if attempt == 2:
                    raise
        progress((at + 256) * 95 // len(image), "Zapis i kontrola Flash. Nie odłączaj zasilania")
    progress(96, "Weryfikacja CRC całego obrazu")
    await retry("C")
    with suppress(TimeoutError):
        await command("X")
    await asyncio.sleep(0.7)
    after = (await wire.chain(target)).split(";")
    if len(after) != 9 or (after[0], after[2], after[3]) != (model, str(address), "APP"):
        raise ProtocolError("Nie potwierdzono startu aplikacji po aktualizacji")
    if expected_version and after[1] != expected_version:
        raise ProtocolError("Aplikacja zgłasza inną wersję. Ponów zapis")
    await asyncio.sleep(2.2)
    reply = await wire.request(f"TX AT+Find={address}",
                               lambda line: bool(re.fullmatch(rf"RX AT\+Find={address},[0-9]+,{model}", line)), 5)
    version = reply.split(",")[1]
    return target, version


class FirmwareManager:
    def __init__(self, hub, download=None):
        self.hub = hub
        self.download = download or self.fetch
        self.prepared = self.task = None
        self.checking = False
        self.state = {"state": "idle", "progress": 0, "message": "Wybierz moduł i sprawdź firmware"}

    @property
    def busy(self):
        return self.checking or (self.task is not None and not self.task.done())

    async def fetch(self, url, maximum):
        from homeassistant.helpers.aiohttp_client import async_get_clientsession

        data = bytearray()
        async with asyncio.timeout(30), async_get_clientsession(self.hub.hass).get(
            url, headers={"User-Agent": "GRYFSMART-HomeAssistant"}
        ) as response:
            response.raise_for_status()
            if response.url.scheme != "https" or (response.content_length or 0) > maximum:
                raise ProtocolError("Nieprawidłowe źródło lub rozmiar aktualizacji")
            async for chunk in response.content.iter_chunked(16384):
                data.extend(chunk)
                if len(data) > maximum:
                    raise ProtocolError("Za duży plik aktualizacji")
        return bytes(data)

    def status(self):
        pending = self.hub.bridge.flash.pending
        return self.state | {"busy": self.busy or self.hub.bridge.owner is not None,
                             "pending": pending, "prepared": self.prepared is not None}

    async def check(self, address, user):
        if self.busy:
            raise ProtocolError("Trwa inna operacja aktualizacji")
        module = self.hub.client.modules[address]
        if module.model not in LIMITS:
            raise ProtocolError("Flash w HA obsługuje R0806T, R0808, S0804 i modele OLD")
        pending = self.hub.bridge.flash.pending
        if pending and pending.split(",")[1:] != [module.model, str(address)]:
            raise ProtocolError("Najpierw dokończ aktualizację poprzedniego modułu")
        self.prepared = None
        self.checking = True
        self.state = {"state": "checking", "progress": 0, "message": "Pobieranie i weryfikacja firmware z GitHub"}
        try:
            release = json.loads(await self.download(f"https://api.github.com/repos/{REPOSITORY}/releases/latest", 1048576))
            if release["draft"] or release["prerelease"]:
                raise ProtocolError("Wydanie firmware nie jest stabilne")
            assets = {asset["name"]: asset for asset in release["assets"]}

            async def asset(name):
                url = assets[name]["browser_download_url"]
                if not url.startswith(f"https://github.com/{REPOSITORY}/releases/download/"):
                    raise ProtocolError("Plik pochodzi spoza publicznego repozytorium firmware")
                return await self.download(url, 1048576)

            manifest = json.loads(await asset("gryfsmart-update.json"))
            items = [item for item in manifest["applications"] if item["model"] == module.model]
            if len(items) != 1:
                raise ProtocolError("Manifest nie wskazuje jednego właściwego firmware")
            item = items[0]
            clock = 11059200 if module.model.endswith("-OLD") else 18432000
            if (item["kind"] != "application" or item["mcu"].lower() != MCUS[module.model].lower()
                    or item["clock_hz"] != clock or not re.fullmatch(r"[0-9]+", item["version"])):
                raise ProtocolError("Niezgodny model, MCU, zegar lub wersja w manifeście")
            if not pending and int(item["version"]) <= int(module.firmware):
                self.state = {"state": "current", "progress": 0, "message": "Moduł ma aktualne lub nowsze oprogramowanie"}
                return self.status()
            data = await asset(item["asset"])
            if not re.fullmatch(r"[0-9a-fA-F]{64}", item["sha256"]) or hashlib.sha256(data).hexdigest() != item["sha256"].lower():
                raise ProtocolError("Suma SHA-256 pobranego HEX nie zgadza się z manifestem")
            image = await asyncio.to_thread(parse_hex, data.decode("ascii"), module.model)
            token = secrets.token_urlsafe(24)
            self.prepared = {"token": token, "user": user, "address": address, "model": module.model,
                             "version": item["version"], "image": image, "expires": time.monotonic() + 600}
            self.state = {"state": "ready", "progress": 0, "module": address, "model": module.model,
                          "current": module.firmware, "latest": item["version"], "sha256": item["sha256"],
                          "message": "HEX zweryfikowany. Aktualizacja wyłączy wyjścia modułu"}
            return self.status() | {"token": token}
        except Exception as error:
            self.state = {"state": "error", "progress": 0, "message": str(error)}
            raise ProtocolError(str(error)) from error
        finally:
            self.checking = False

    async def start(self, token, user, confirmed):
        item = self.prepared
        if (self.busy or self.hub.bridge.owner is not None or not item or not confirmed
                or item["user"] != user or not secrets.compare_digest(item["token"], token)
                or time.monotonic() > item["expires"]):
            raise ProtocolError("Sprawdź firmware ponownie i potwierdź aktualizację przy wolnym porcie")
        self.prepared = None
        self.state = self.state | {"state": "running", "message": "Przejmowanie portu do aktualizacji"}
        self.task = asyncio.create_task(self.run(item), name="gryfsmart-local-flash")
        return self.status()

    async def run(self, item):
        wire = FlashWire()
        try:
            await wire.open(self.hub.bridge)

            def progress(percent, message):
                self.state.update(progress=percent, message=message)

            _, version = await update_image(wire, item["image"], item["model"], item["address"],
                                             self.hub.bridge.flash.pending, progress, item["version"],
                                             max((module.position - 1 for module in self.hub.client.modules.values()), default=0))
            if version != item["version"]:
                raise ProtocolError("Po aktualizacji moduł zgłasza inną wersję. Ponów zapis")
            if await wire.control("END") != "END":
                raise ProtocolError("Nie potwierdzono zwolnienia blokady Flash")
            self.hub.client.modules[item["address"]].firmware = version
            self.state.update(state="done", progress=100, message="Flash zweryfikowany. Aplikacja uruchomiona. HA wznowi odczyty")
        except asyncio.CancelledError:
            self.state.update(state="error", message="Aktualizacja przerwana. Ponów zapis tego samego modułu")
            raise
        except Exception as error:
            self.state.update(state="error", message=str(error))
        finally:
            await wire.close()

    async def stop(self):
        if self.task and not self.task.done():
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)
