"""Authenticated, exclusive configuration sessions for GRYFEXPERT.

GRYFHA/1 carries application commands and negotiated, durable CHAIN1 updates.
Flash completion requires correlated bootloader and application replies.
"""

import asyncio
import hmac
import logging
import re
import secrets
from contextlib import AsyncExitStack, asynccontextmanager, suppress

from .flash import FlashInterlock
from .protocol import ProtocolError

_LOGGER = logging.getLogger(__name__)


class ExpertBridge:
    def __init__(self, hub, store=None):
        self.hub = hub
        self.flash = FlashInterlock(hub.client, store)
        self.server = None
        self.local_server = None
        self.local_key = secrets.token_hex(16)
        self.tasks = set()
        self.owner = None
        self.stopping = False

    async def start(self):
        await self.flash.load()
        settings = self.hub.client.settings
        if settings.get("expert_enabled", False) and not re.fullmatch(r"[0-9a-fA-F]{32}", settings.get("expert_key", "")):
            raise ValueError("GRYFEXPERT requires a 32-character hexadecimal pairing key")
        self.local_server = await asyncio.start_server(
            lambda reader, writer: self.accept(reader, writer, local=True), "127.0.0.1", 0, limit=1102
        )
        if not settings.get("expert_enabled", False):
            return
        self.server = await asyncio.start_server(
            self.accept, "0.0.0.0", settings.get("expert_port", 4212), limit=1102
        )

    def accept(self, reader, writer, local=False):
        # Bound unauthenticated connections as well as the active session.
        if self.stopping or len(self.tasks) >= 8:
            writer.close()
            return
        task = asyncio.create_task(self.session(reader, writer, local), name="gryfsmart-expert")
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)

    @staticmethod
    async def line(reader):
        async with asyncio.timeout(8):
            data = await reader.readuntil(b"\r")
        if len(data) > 1101 or any(byte < 32 or byte > 126 for byte in data[:-1]):
            raise ProtocolError("Invalid bridge frame")
        return data[:-1].decode("ascii")

    @staticmethod
    async def send(writer, line):
        writer.write((line + "\r").encode("ascii"))
        async with asyncio.timeout(3):
            await writer.drain()

    @asynccontextmanager
    async def lease(self):
        client = self.hub.client
        async with AsyncExitStack() as stack:
            async with asyncio.timeout(5):
                await stack.enter_async_context(self.hub.wire_gate)
                async with client.control_lock, client.lock:
                    client.service_active = True
            try:
                yield
            finally:
                client.service_active = False
                self.hub.changed()

    async def session(self, reader, writer, local=False):
        sender = None
        claimed = False
        client = self.hub.client
        settings = client.settings
        try:
            hello = await self.line(reader)
            key = self.local_key if local else settings["expert_key"]
            identifier = "HA-LOCAL" if local else settings.get("expert_id", "HA-1")
            expected = f"GRYFHA/1 HELLO {key} {identifier}"
            if not hmac.compare_digest(hello, expected):
                await self.send(writer, "ERROR AUTH")
                return
            if self.owner is not None or self.stopping:
                await self.send(writer, "ERROR BUSY")
                return
            self.owner = asyncio.current_task()
            claimed = True
            # The hub gate covers reconnects and multi-request refreshes. The
            # control lock lets an already running user command finish first.
            async with self.lease():
                try:
                    self.hub.changed()
                    await client.close()
                    queue = asyncio.Queue(maxsize=256)

                    def receive(line):
                        self.flash.observe(line)
                        try:
                            queue.put_nowait(line)
                        except asyncio.QueueFull:
                            writer.close()

                    client.service_receive = receive
                    await client.connect()
                    await self.send(writer, expected.replace(" HELLO ", " READY "))

                    async def forward():
                        while True:
                            await self.send(writer, "RX " + await queue.get())

                    sender = asyncio.create_task(forward(), name="gryfsmart-expert-rx")
                    sender.add_done_callback(lambda task: writer.close())
                    while True:
                        line = await self.line(reader)
                        if line == "BYE":
                            break
                        if line == "PING":
                            if not client.connected:
                                raise ProtocolError("Module connection lost")
                            await self.send(writer, "PONG")
                            continue
                        control = re.fullmatch(r"CTRL ([0-9]{1,9}) (.+)", line)
                        if control:
                            try:
                                reply = "OK " + await self.flash.control(control[2])
                            except (OSError, ProtocolError) as error:
                                _LOGGER.debug("Flash control rejected: %s", error)
                                reply = "ERROR Flash verification or persistence failed"
                            await self.send(writer, f"CTRL {control[1]} {reply}")
                            self.hub.changed()
                            continue
                        command = line[3:] if line.startswith("TX ") else ""
                        if len(command) > 199 or not re.fullmatch(r"AT\+[A-Za-z][A-Za-z0-9]*=.*", command):
                            raise ProtocolError("Unsupported configuration command")
                        self.flash.validate(command)
                        if not client.connected:
                            raise ProtocolError("Module connection lost")
                        client.writer.write((command + "\r").encode("ascii"))
                        async with asyncio.timeout(3):
                            await client.writer.drain()
                finally:
                    if sender:
                        sender.cancel()
                        await asyncio.gather(sender, return_exceptions=True)
                    # Discard fragments and delayed replies. The monitor opens a
                    # fresh stream and reads a new state snapshot before polling.
                    await client.close()
                    client.service_receive = None
                    self.flash.reset_session()
        except (OSError, TimeoutError, ValueError, ProtocolError,
                asyncio.IncompleteReadError, asyncio.LimitOverrunError) as error:
            _LOGGER.debug("GRYFEXPERT session ended: %s", error)
        finally:
            if claimed:
                self.owner = None
            writer.close()
            with suppress(OSError, TimeoutError):
                await asyncio.wait_for(writer.wait_closed(), 1)

    async def stop(self):
        self.stopping = True
        if self.server:
            self.server.close()
            await self.server.wait_closed()
        if self.local_server:
            self.local_server.close()
            await self.local_server.wait_closed()
        for task in tuple(self.tasks):
            task.cancel()
        await asyncio.gather(*self.tasks, return_exceptions=True)
