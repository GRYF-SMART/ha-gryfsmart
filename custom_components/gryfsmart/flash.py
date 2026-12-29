"""Durable, target-bound CHAIN1 and CHAIN2 update interlock and completion proof."""

import base64
import re
from dataclasses import asdict

from .protocol import Module, ProtocolError, StateStore, crc16

LIMITS = {"R0806T": 0x1E000, "R0808": 0x3E000, "S0804": 0x1E000,
          "S0804-OLD": 0xE000, "R0806T-OLD": 0xF000, "S0804-OLD-1284": 0x1E000,
          "R0808-STM": 0x70000, "LED0812-STM": 0x70000}
PROBE = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/ABCDEFGHIJKLMNOPQRSTUV=="
TARGET = r"([0-9A-F]{1,2}),(R0806T|R0808|S0804|S0804-OLD|R0806T-OLD|S0804-OLD-1284|R0808-STM|LED0812-STM),([1-9]|[12][0-9]|3[0-5])"


class FlashInterlock:
    def __init__(self, client, store=None):
        self.client, self.store = client, store
        self.pending = ""
        self.loaded = False
        self.storage_ok = store is not None
        self.reset_session()

    def reset_session(self):
        self.active = False
        self.reset_proof()

    def reset_proof(self):
        self.verified = self.started = self.app = self.found = False
        self.image = self.fast = False
        self.next_part = None
        self.find_requested = False
        self.requests = {}

    async def load(self):
        if self.loaded:
            return
        if self.store:
            data = await self.store.async_load() or {}
            self.pending = data.get("target", "")
            if self.pending:
                match = re.fullmatch(TARGET, self.pending)
                if not match or int(match[1], 16) > 34:
                    raise ProtocolError("Invalid pending Flash target")
                modules = [Module(**record) for record in data.get("modules", [])]
                if not modules:
                    raise ProtocolError("Missing module inventory for Flash recovery")
                self.client.modules = {module.id: module for module in modules}
                self.client.store = StateStore(self.client.modules)
        self.client.recovery_pending = bool(self.pending)
        self.loaded = True

    async def control(self, command):
        if command == "CAPS":
            return f"CAPS {'CHAIN1' if self.storage_ok else 'UNAVAILABLE'} {self.pending or '-'}"
        if self.storage_ok and (command == "SUPPORTS CHAIN2" or (command.startswith("SUPPORTS ") and command[9:] in LIMITS)):
            return command
        begin = re.fullmatch("BEGIN " + TARGET, command)
        if begin and int(begin[1], 16) <= 34:
            target = command[6:]
            if not self.storage_ok or (self.pending and self.pending != target):
                raise ProtocolError("Pending update of another module or unavailable storage")
            if not self.client.modules:
                raise ProtocolError("Missing module inventory")
            # Persist before allowing any bootloader command or acknowledging BEGIN.
            self.pending = target
            self.client.recovery_pending = True
            try:
                await self.store.async_save({"target": target, "modules": [
                    asdict(module) for module in self.client.modules.values()]})
            except Exception:
                self.storage_ok = False
                raise
            self.reset_session()
            self.active = True
            return "BEGIN"
        if command == "END" and self.active and self.verified and self.started and self.app and self.found:
            # Failure leaves the previous durable target and blocks HA commands.
            await self.store.async_save({"target": "", "modules": []})
            self.pending = ""
            self.client.recovery_pending = False
            self.reset_session()
            return "END"
        raise ProtocolError("Flash CRC, application start and identity must be confirmed")

    def validate(self, command):
        discovery = re.fullmatch(r"AT\+Discovery=([0-9A-F]{1,2}),([0-9A-F]{1,4})", command)
        find = re.fullmatch(r"AT\+Find=(?:[0-9]|[12][0-9]|3[0-5])", command)
        if discovery and int(discovery[1], 16) <= 34:
            self.track(discovery[2], discovery[1], "I")
            return
        if find:
            if self.active and self.app and command == "AT+Find=" + self.pending.split(",")[2]:
                self.find_requested = True
            return
        chain = re.fullmatch(r"AT\+Chain=([0-9A-F]{1,2}),([0-9A-F]{1,4}),([BZDWRCXEQPF]),([0-9A-F]{1,5}),([A-Za-z0-9+/=]{0,88})\*([0-9A-F]{4})", command)
        if not chain:
            if self.pending or re.match(r"AT\+(BOOT|CHAIN|FLASH)", command, re.IGNORECASE):
                raise ProtocolError("Flash recovery blocks application commands")
            return
        if not self.active or not self.pending or crc16(command[9:command.rfind("*")]) != int(chain[6], 16):
            raise ProtocolError("CHAIN1 requires an active verified update session")
        hops, _, op, address, data, _ = chain.groups()
        at = int(address, 16)
        target_hops, model, _ = self.pending.split(",")
        limit = LIMITS[model]
        quiet = (model in ("S0804-OLD", "R0806T-OLD") and op == "E" and at == 0 and data == "1"
                 and int(target_hops, 16) < int(hops, 16) <= 34)
        if op not in ("P", "Q") and not re.fullmatch("[0-9A-F]*", data):
            raise ProtocolError("Invalid hexadecimal payload")
        page_offset = at % 256
        fast_write = self.fast and self.image and not self.verified
        valid = {
            "Q": at == 0 and not self.image and data == PROBE,
            "P": fast_write and at < limit and at % 64 == 0 and (not page_offset or at == self.next_part)
                 and bool(re.fullmatch(r"[a-zA-Z0-9+/]{85}[AQgw]==", data)),
            "F": fast_write and at % 256 == 0 and 1 <= len(data) <= 4 and 0 < int(data, 16) <= 4096
                 and int(data, 16) % 256 == 0 and at + int(data, 16) <= limit,
            "B": (at == 0 and not data) or (at == limit and bool(re.fullmatch(r"[0-9A-F]{8}", data))),
            "Z": at < limit and at % 256 == 0 and not data,
            "D": at < 256 and at % 32 == 0 and len(data) == 64,
            "W": at < limit and at % 256 == 0 and not data,
            "R": at + 32 <= limit and data == "20",
            "C": at == 0 and not data and self.image,
            "X": at == 0 and not data and self.verified,
            "E": at == 0 and data == "1",
        }
        if (hops != target_hops and not quiet) or not valid[op]:
            raise ProtocolError("Invalid Flash operation or target")
        if op == "B":
            negotiated = self.fast and at == limit
            self.reset_proof()
            self.fast = negotiated
        if op == "Q":
            self.fast = False
        if op == "P":
            if len(base64.b64decode(data, validate=True)) != 64:
                raise ProtocolError("Invalid CHAIN2 fragment")
            self.next_part = at + 64 if page_offset != 192 else None
        elif op != "E":
            self.next_part = None
        if op in ("Z", "D", "W", "C", "P", "F"):
            self.verified = self.started = self.app = self.found = False
            self.find_requested = False
            self.requests.clear()
        if op == "X":
            self.started = True
            self.app = self.found = False
        if op == "P" and page_offset != 192:
            return
        self.track(chain[2], hops, op, at == limit if op == "B" else False)

    def track(self, sequence, hops, operation, image=False):
        self.requests[sequence] = (hops, operation, image)
        if len(self.requests) > 32:
            self.requests.pop(next(iter(self.requests)))

    def observe(self, line):
        if not self.active or not self.pending:
            return
        hops, model, address = self.pending.split(",")
        if self.app and self.find_requested and re.fullmatch(r"AT\+Find=" + address + r",[0-9]+," + model, line):
            self.found = True
        match = re.fullmatch(r"Chain=([0-9A-F]+),OK,(.*)\*([0-9A-F]{4})", line)
        if not match or crc16(line[6:line.rfind("*")]) != int(match[3], 16):
            return
        request = self.requests.pop(match[1], None)
        if request is None or request[0] != hops:
            return
        if request[1] == "Q" and match[2] == "CHAIN2" and not self.image:
            self.fast = True
        if request[1] == "B" and request[2] and match[2] in ("DONE", "BEGIN"):
            self.image = True
        if request[1] == "C" and self.image and match[2] in ("DONE", "COMMITTED"):
            self.verified = True
        if request[1] == "I" and self.started:
            info = match[2].split(";")
            self.app = len(info) == 9 and info[0] == model and info[2] == address and info[3] == "APP" and info[8] == "CHAIN1"
