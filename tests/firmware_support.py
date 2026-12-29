"""Byte-accurate bootloader peer shared by local update integration tests."""

import asyncio
import base64
import importlib
import types
import zlib
from unittest.mock import patch

from .support import client, name, protocol
from .test_flash import MemoryStore

firmware = importlib.import_module(name + ".firmware")
ExpertBridge = importlib.import_module(name + ".bridge").ExpertBridge


async def boot_fixture(model="R0806T", fault="none", serial_transport=False, fast=False):
    limit = firmware.LIMITS[model]
    initial = "10" if model == "R0806T-OLD" else "1" if model == "S0804-OLD" else "37"
    latest = "11" if model == "R0806T-OLD" else "2" if model == "S0804-OLD" else "38"
    boot = "v15-old644p" if model == "R0806T-OLD" else "v1-s0804-old" if model == "S0804-OLD" else "v13-chain1-jtag-off"
    if model == "S0804-OLD-1284":
        initial, latest = "42", "45"
    if model.endswith("-STM"):
        initial, latest = "3", "5"
        boot = "v2-stm32-led" if model == "LED0812-STM" else "v3-stm32-basic"
    state = {"app": True, "verified": False, "completed": False, "fault_used": False,
             "page_at": 0, "crc": None, "pages": set(), "reads": 0}
    memory, page = bytearray(b"\xff" * limit), bytearray(256)
    writers, tasks, errors, commands = set(), set(), [], []

    async def peer(reader, writer):
        tasks.add(asyncio.current_task())
        writers.add(writer)

        def response(sequence, payload="DONE", status="OK"):
            body = f"{sequence},{status},{payload}"
            return f"Chain={body}*{protocol.crc16(body):04X}"

        try:
            while True:
                command = (await reader.readuntil(b"\r"))[:-1].decode("ascii")
                if not command:
                    continue
                commands.append(command)
                version = latest if state["completed"] else initial
                reply = None
                if command.startswith("AT+Find=") and state["app"]:
                    reply = f"AT+Find=2,{version},{model}"
                elif command.startswith("AT+Discovery="):
                    hop, sequence = command[13:].split(",")
                    if hop == "0":
                        mode = f"{version};2;APP" if state["app"] else "UNKNOWN;0;BOOT"
                        who = "S0804" if model == "S0804-OLD-1284" and not state["app"] else model
                        reply = response(sequence, f"{who};{mode};{firmware.MCUS[model]};{boot};0;0;CHAIN1")
                elif command.startswith("AT+Chain="):
                    body, checksum = command[9:].split("*")
                    assert protocol.crc16(body) == int(checksum, 16)
                    hop, sequence, op, at, data = body.split(",")
                    at = int(at, 16)
                    assert hop == "0", "Foreign module write"
                    reply = response(sequence)
                    if op == "Q":
                        assert data == firmware.PROBE and at == 0
                        reply = response(sequence, "CHAIN2" if fast else "OP", "OK" if fast else "ERR")
                    elif op == "P":
                        assert fast and at + 64 <= limit and at % 64 == 0
                        memory[at:at+64] = base64.b64decode(data, validate=True)
                        if at % 256 == 192:
                            state["pages"].add(at-192)
                            if fault == "lost-part" and not state["fault_used"]:
                                state["fault_used"] = True
                                reply = response(sequence, "INCOMPLETE_PAGE", "ERR")
                        else:
                            reply = None
                    elif op == "F":
                        count = int(data, 16)
                        assert fast and at % 256 == 0 and 0 < count <= 4096 and at + count <= limit
                        memory[at:at+count] = b"\xff" * count
                        state["pages"].update(range(at, at+count, 256))
                    elif op == "B":
                        state.update(app=False, verified=False)
                        if at:
                            assert at == limit
                            if model.endswith("-STM"):
                                reply = response(sequence, "BEGIN")
                            state["crc"] = int(data, 16)
                            state["pages"].clear()
                    elif op == "Z":
                        state["page_at"] = at
                        page[:] = b"\xff" * 256
                    elif op == "D":
                        page[at:at + 32] = bytes.fromhex(data)
                        if fault == "disconnect" and not state["fault_used"]:
                            state["fault_used"] = True
                            return
                    elif op == "W":
                        assert at == state["page_at"] and at % 256 == 0 and at + 256 <= limit
                        memory[at:at + 256] = page
                        state["pages"].add(at)
                        if fault == "lost-write" and not state["fault_used"]:
                            state["fault_used"] = True
                            reply = None
                    elif op == "R":
                        state["reads"] += 1
                        reply = response(sequence, memory[at:at + 32].hex().upper())
                    elif op == "C":
                        assert len(state["pages"]) == limit // 256
                        state["verified"] = zlib.crc32(memory) == state["crc"] and fault != "bad-crc"
                        reply = response(sequence, "DONE" if state["verified"] else "IMAGE_CRC", "OK" if state["verified"] else "ERR")
                        if state["verified"] and model.endswith("-STM"):
                            reply = response(sequence, "COMMITTED")
                    elif op == "X":
                        assert state["verified"]
                        state.update(app=True, completed=True)
                    else:
                        raise AssertionError("Unexpected operation " + op)
                if reply:
                    writer.write((reply + "\r").encode("ascii"))
                    await writer.drain()
        except (asyncio.IncompleteReadError, ConnectionError):
            pass
        except Exception as error:
            errors.append(str(error))
        finally:
            writer.close()
            await writer.wait_closed()
            writers.discard(writer)
            tasks.discard(asyncio.current_task())

    server = await asyncio.start_server(peer, "127.0.0.1", 0)
    settings = {"connection": "ethernet", "host": "127.0.0.1", "port": server.sockets[0].getsockname()[1]}
    serial_patch = None
    if serial_transport:
        import serial
        url = f"socket://127.0.0.1:{settings['port']}"
        serial_patch = patch.object(serial, "Serial", lambda **options: serial.serial_for_url(url, do_not_open=True, **options))
        serial_patch.start()
        settings.update(connection="serial", device=url)
    store = MemoryStore()

    async def hub():
        wire = client.GryfClient(settings)
        wire.modules = {2: protocol.Module(2, model, initial, position=1)}
        wire.store = protocol.StateStore(wire.modules)
        result = types.SimpleNamespace(client=wire, wire_gate=asyncio.Lock(), changed=lambda: None)
        result.bridge = ExpertBridge(result, store)
        await result.bridge.start()
        return result

    current = await hub()

    async def restart():
        nonlocal current
        await current.bridge.stop()
        await current.client.close()
        current = await hub()
        return current

    async def stop():
        await current.bridge.stop()
        await current.client.close()
        for writer in tuple(writers):
            writer.close()
        await asyncio.gather(*tasks, return_exceptions=True)
        server.close()
        await server.wait_closed()
        if serial_patch:
            serial_patch.stop()

    return types.SimpleNamespace(hub=current, memory=memory, state=state, errors=errors,
                                 commands=commands, latest=latest, store=store, restart=restart, stop=stop)
