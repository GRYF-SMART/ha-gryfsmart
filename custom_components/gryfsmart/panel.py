"""Admin-only custom panel and authenticated, bounded rule-edit sessions."""

import asyncio
import copy
import secrets
import time
from pathlib import Path

import voluptuous as vol
from homeassistant.components import frontend, panel_custom, websocket_api
from homeassistant.components.http import StaticPathConfig

from . import audit, project_rules, rules
from .branch_import import branches_command
from .cloud import CloudError, CloudManager
from .cloud_editor import CloudEditor
from .commands import CATALOG
from .const import BAUDRATE, DEFAULT_PORT, VERSION
from .gateways import connection_info, manager
from .monitoring import MONITOR, MonitoringError
from .polling import status
from .project_names import name_value, project_labels
from .protocol import ProtocolError
from .service_tools import service
from .system import system_entities

KEY = "gryfsmart_config_panel"
PATH = "gryfsmart-config"
EXPERT_PATH = "gryfexpert"


async def register(hass, entry, hub):
    state = hass.data.setdefault(
        KEY,
        {
            "entries": {},
            "snapshots": {},
            "registered": False,
            "visible": False,
            "lock": asyncio.Lock(),
            "names_lock": asyncio.Lock(),
            "diagnostics_lock": asyncio.Lock(),
            "diagnostics": {},
        },
    )
    async with state["lock"]:
        if "cloud" not in state:
            state["cloud"] = CloudManager(hass)
            state["cloud_editor"] = CloudEditor(state["cloud"])
        if not state["registered"]:
            await hass.http.async_register_static_paths(
                [
                    StaticPathConfig(
                        "/gryfsmart-panel", str(Path(__file__).parent / "frontend"), False
                    )
                ]
            )
            await hass.http.async_register_static_paths(
                [
                    StaticPathConfig(
                        "/gryfsmart-system", str(Path(__file__).parent / "frontend"), False
                    )
                ]
            )
            frontend.add_extra_js_url(hass, f"/gryfsmart-system/system-card.js?v={VERSION}")
            frontend.add_extra_js_url(hass, f"/gryfsmart-system/thermostat-card.js?v={VERSION}")
            frontend.add_extra_js_url(hass, f"/gryfsmart-system/door-card.js?v={VERSION}")
            frontend.add_extra_js_url(hass, f"/gryfsmart-system/gate-card.js?v={VERSION}")
            frontend.add_extra_js_url(hass, f"/gryfsmart-system/room-card.js?v={VERSION}")
            frontend.add_extra_js_url(hass, f"/gryfsmart-system/home-card.js?v={VERSION}")
            websocket_api.async_register_command(hass, config_command)
            websocket_api.async_register_command(hass, system_entities_command)
            websocket_api.async_register_command(hass, refresh_names_command)
            websocket_api.async_register_command(hass, names_command)
            websocket_api.async_register_command(hass, firmware_command)
            websocket_api.async_register_command(hass, cloud_command)
            websocket_api.async_register_command(hass, monitoring_command)
            state["registered"] = True
        state["entries"][entry.entry_id] = (entry, hub)
        if not state["visible"]:
            registered = []
            try:
                for path, title in ((PATH, None), (EXPERT_PATH, "GRYFEXPERT")):
                    await panel_custom.async_register_panel(
                        hass,
                        frontend_url_path=path,
                        webcomponent_name="gryfsmart-config",
                        sidebar_title=title,
                        sidebar_icon="mdi:cog-transfer",
                        module_url=f"/gryfsmart-panel/panel.js?v={VERSION}",
                        require_admin=True,
                    )
                    registered.append(path)
            except Exception:
                for path in registered:
                    frontend.async_remove_panel(hass, path)
                raise
            state["visible"] = True


def unregister(hass, entry):
    state = hass.data.get(KEY)
    if not state:
        return
    state["entries"].pop(entry.entry_id, None)
    state["cloud"].discard_entry(entry.entry_id)
    state["cloud_editor"].discard_entry(entry.entry_id)
    state["diagnostics"].pop(entry.entry_id, None)
    state["snapshots"] = {t: s for t, s in state["snapshots"].items() if s[1] != entry.entry_id}
    if not state["entries"] and state["visible"]:
        state["cloud"].clear()
        state["cloud_editor"].clear()
        frontend.async_remove_panel(hass, PATH)
        frontend.async_remove_panel(hass, EXPERT_PATH)
        state["visible"] = False


@websocket_api.websocket_command({
    vol.Required("type"): "gryfsmart/cloud",
    vol.Required("action"): vol.In([
        "status", "login", "logout", "projects", "versions", "preview", "import",
        "rule_read", "rule_new", "rule_save",
    ]),
    vol.Optional("login"): vol.All(str, vol.Length(max=254)),
    vol.Optional("password"): vol.All(str, vol.Length(max=1024)),
    vol.Optional("project"): vol.All(str, vol.Length(max=36)),
    vol.Optional("revision"): vol.All(int, vol.Range(min=1)),
    vol.Optional("after"): vol.All(str, vol.Length(max=32)),
    vol.Optional("before"): vol.All(int, vol.Range(min=1)),
    vol.Optional("entry"): str,
    vol.Optional("token"): vol.All(str, vol.Length(max=128)),
    vol.Optional("edit_token"): vol.All(str, vol.Length(max=128)),
    vol.Optional("module"): vol.All(int, vol.Range(min=1, max=35)),
    vol.Optional("rule"): vol.All(int, vol.Range(min=1, max=16)),
    vol.Optional("name"): vol.All(str, vol.Length(max=100)),
    vol.Optional("configuration"): dict,
})
@websocket_api.async_response
async def cloud_command(hass, connection, message):
    if not connection.user.is_admin:
        connection.send_error(message["id"], "unauthorized", "Chmura wymaga administratora HA")
        return
    state = hass.data.get(KEY)
    if not state or not state["entries"]:
        connection.send_error(message["id"], "not_ready", "Integracja nie jest gotowa")
        return
    try:
        if message["action"].startswith("rule_"):
            result = await state["cloud_editor"].handle(connection, message)
        else:
            if message["action"] in ("login", "logout"):
                state["cloud_editor"].discard_user(connection.user.id)
            result = await state["cloud"].handle(connection, message)
        connection.send_result(message["id"], result)
    except CloudError as error:
        connection.send_error(message["id"], error.code, str(error))
    except ProtocolError as error:
        connection.send_error(message["id"], "cloud_rule_error", str(error))
    except (KeyError, ValueError, TypeError, OSError, TimeoutError):
        connection.send_error(message["id"], "cloud_invalid_request", "Nieprawidłowe żądanie chmury")


@websocket_api.websocket_command({
    vol.Required("type"): "gryfsmart/monitoring",
    vol.Required("entry"): vol.All(str, vol.Length(min=1, max=128)),
    vol.Required("action"): vol.In(["status", "enable", "pause", "resume"]),
    vol.Optional("token"): vol.All(str, vol.Length(max=128)),
    vol.Optional("key"): vol.All(str, vol.Length(max=128)),
})
@websocket_api.async_response
async def monitoring_command(hass, connection, message):
    if not connection.user.is_admin:
        connection.send_error(message["id"], "unauthorized", "Wymagany jest administrator HA.")
        return
    try:
        result = await hass.data[MONITOR].handle(connection.user, message)
    except CloudError as error:
        connection.send_error(message["id"], error.code, str(error))
    except MonitoringError as error:
        connection.send_error(message["id"], "monitoring_error", str(error))
    except Exception:
        connection.send_error(message["id"], "monitoring_error", "Nie udało się potwierdzić operacji GRYF360.")
    else:
        connection.send_result(message["id"], result)


def network_summary(entry_id, entry, hub, diagnostics=None):
    """Use cached state only; opening GRYFEXPERT never starts a hardware query."""
    client = hub.client
    settings = client.settings
    serial = settings["connection"] == "serial"
    return {
        "entry": entry_id,
        "title": entry.title,
        "version": VERSION,
        "error_history": True,
        "connection": {
            **connection_info(entry, hub, manager(hub.hass).devices),
            "transport": settings["connection"],
            "target": settings["device"] if serial else f"{settings['host']}:{settings.get('port', DEFAULT_PORT)}",
            "parameters": f"{BAUDRATE} · 8N1" if serial else "TCP",
            "connected": client.connected,
            "session": "recovery" if client.recovery_pending else "active" if client.service_active else "ready",
        },
        "diagnostics": diagnostics,
        "modules": [
            {
                "id": m.id,
                "model": m.model,
                "firmware": m.firmware,
                "health": status(client, m),
                "service_supported": (m.model in CATALOG["commands"]["RST"]["models"]
                                      and int(m.firmware) >= CATALOG["current_firmware"][m.model]),
                "online": bool(client.store.states.get(m.id) and client.store.states[m.id].online),
                "inputs": m.inputs,
                "outputs": m.outputs,
                "shutters": m.shutters,
                "pwm": m.pwm,
                "led_channels": m.led_channels,
                "temperature": bool(m.thermostats),
                "editable": not (m.old or m.mini),
                "old_shutter": m.old_shutter,
                "remote_slots": m.remote_slots,
                "flags": m.flags,
                "schedule": m.stm and int(m.firmware) >= 4,
            }
            for m in client.modules.values()
        ],
    }


async def check_connection(hub):
    """Explicit read-only status check under the same gate as the service bridge."""
    client = hub.client
    if client.service_active or client.recovery_pending:
        raise ProtocolError("Test jest niedostępny podczas sesji serwisowej lub odzyskiwania Flash")
    async with asyncio.timeout(5):
        await hub.wire_gate.acquire()
    try:
        if client.service_active or client.recovery_pending:
            raise ProtocolError("Test jest niedostępny podczas sesji serwisowej lub odzyskiwania Flash")
        if not client.connected:
            raise ProtocolError("Brak połączenia z portem. Sprawdź ustawienia integracji GRYFSMART")
        started = time.monotonic()
        async with asyncio.timeout(120):
            await client.refresh()
        return {
            "checked_at": time.time(),
            "duration_ms": round((time.monotonic() - started) * 1000),
            "responding": sum(bool(client.store.states.get(m.id) and client.store.states[m.id].online) for m in client.modules.values()),
            "total": len(client.modules),
        }
    finally:
        hub.wire_gate.release()


@websocket_api.websocket_command({
    vol.Required("type"): "gryfsmart/firmware",
    vol.Required("action"): vol.In(["status", "check", "start"]),
    vol.Required("entry"): str,
    vol.Optional("module"): vol.All(int, vol.Range(min=1, max=35)),
    vol.Optional("token"): str,
    vol.Optional("confirmed", default=False): bool,
})
@websocket_api.async_response
async def firmware_command(hass, connection, message):
    if not connection.user.is_admin:
        connection.send_error(message["id"], "unauthorized", "Aktualizacja wymaga administratora")
        return
    try:
        _, hub = hass.data[KEY]["entries"][message["entry"]]
        manager = hub.firmware
        if message["action"] == "check":
            result = await manager.check(message["module"], connection.user.id)
        elif message["action"] == "start":
            result = await manager.start(message["token"], connection.user.id, message["confirmed"])
        else:
            result = manager.status()
        connection.send_result(message["id"], result)
    except (KeyError, ValueError, ProtocolError, OSError, TimeoutError) as error:
        connection.send_error(message["id"], "firmware_error", str(error))


@websocket_api.websocket_command(
    {
        vol.Required("type"): "gryfsmart/config",
        vol.Required("action"): vol.In(["modules", "diagnostics", "read", "save", "service", "audit",
                                         "inputs", "errors", "cloud_free", "read_free"]),
        vol.Optional("cursor"): vol.All(int, vol.Range(min=0)),
        vol.Optional("epoch"): str,
        vol.Optional("mode"): vol.In(["start", "stop", "report", "scan", "summary", "details", "compare"]),
        vol.Optional("project"): dict,
        vol.Optional("operation"): vol.In(["module", "position", "outputs", "pwm", "history", "restart"]),
        vol.Optional("confirmed"): bool,
        vol.Optional("entry"): str,
        vol.Optional("module"): vol.All(int, vol.Range(min=1, max=35)),
        vol.Optional("rule"): vol.All(int, vol.Range(min=1, max=16)),
        vol.Optional("token"): str,
        vol.Optional("configuration"): dict,
    }
)
@websocket_api.async_response
async def config_command(hass, connection, message):
    if not connection.user.is_admin:
        connection.send_error(message["id"], "unauthorized", "Konfiguracja wymaga administratora")
        return
    state = hass.data.get(KEY)
    if not state:
        connection.send_error(message["id"], "not_ready", "Integracja nie jest gotowa")
        return
    try:
        action = message["action"]
        if action == "modules":
            result = [
                network_summary(entry_id, entry, hub, state["diagnostics"].get(entry_id))
                for entry_id, (entry, hub) in state["entries"].items()
            ]
        elif action in ("inputs", "errors", "cloud_free"):
            entry_id = message["entry"]
            _, hub = state["entries"][entry_id]
            client = hub.client
            if action == "inputs":
                if not client.connected or client.service_active or client.recovery_pending:
                    raise ProtocolError("Nasłuch niedostępny. Sprawdź połączenie i sesję serwisową.")
                result = client.monitor.input_changes(message.get("epoch"), message.get("cursor"))
            elif action == "errors":
                result = {"errors": list(client.monitor.failures)}
            else:
                prepared = state["cloud"].get_prepared(connection.user.id, entry_id, message["token"])
                if prepared.hub is not hub:
                    raise ProtocolError("Otwórz projekt dla tej instalacji")
                result = {"rule": project_rules.first_vacant(prepared.project, client.modules, message["module"])}
        elif action == "audit":
            entry_id = message["entry"]
            _, hub = state["entries"][entry_id]
            project = message.get("project")
            if message["mode"] == "compare" and message.get("token"):
                prepared = state["cloud"].get_prepared(connection.user.id, entry_id, message["token"])
                if prepared.hub is not hub:
                    raise ProtocolError("Wybierz projekt dla tej instalacji")
                project = prepared.project
            result = audit.operation(hub, message["mode"], message.get("module"), project)
        elif action in ("diagnostics", "service"):
            entry_id = message["entry"]
            entry, hub = state["entries"][entry_id]
            if state["diagnostics_lock"].locked():
                raise ProtocolError("Test połączenia już trwa")
            async with state["diagnostics_lock"]:
                if action == "service":
                    note = await service(hub, message["module"], message["operation"], message.get("confirmed", False))
                    report = state["diagnostics"].get(entry_id)
                else:
                    report = await check_connection(hub)
                if state["entries"].get(entry_id) != (entry, hub):
                    raise ProtocolError("Integracja została przeładowana; powtórz test")
                if action == "diagnostics":
                    state["diagnostics"][entry_id] = report
                result = network_summary(entry_id, entry, hub, report)
                if action == "service":
                    result["note"] = note
        else:
            entry_id, address, number = message["entry"], message["module"], message["rule"]
            _, hub = state["entries"][entry_id]
            now = time.monotonic()
            snapshots = state["snapshots"]
            for token in list(snapshots):
                if now - snapshots[token][0] > 600:
                    snapshots.pop(token)
            if action in ("read", "read_free"):
                rule = await hub.client.read_rule(address, number)
                if state["entries"].get(entry_id, (None, None))[1] is not hub:
                    raise ProtocolError("Instalacja została przeładowana. Powtórz odczyt.")
                if action == "read_free" and not rules.vacant(rule):
                    connection.send_result(message["id"], {"occupied": True})
                    return
                # Each admin may keep one bounded snapshot per module/rule.
                for token, snapshot in list(snapshots.items()):
                    if snapshot[1:5] == (entry_id, address, number, connection.user.id):
                        snapshots.pop(token)
                token = secrets.token_urlsafe(24)
                if len(snapshots) >= 256:
                    snapshots.pop(next(iter(snapshots)))
                snapshots[token] = (
                    now,
                    entry_id,
                    address,
                    number,
                    connection.user.id,
                    copy.deepcopy(rule),
                    hub,
                )
                result = {"configuration": rule, "token": token}
                if hasattr(hub, "rule_store"):
                    backups = await hub.rule_store.async_load() or {}
                    result["backup"] = backups.get(f"{hub.client.modules[address].model}:{address}:{number}")
            else:
                snapshot = snapshots.pop(message["token"], None)
                if (
                    snapshot is None
                    or snapshot[1:5] != (entry_id, address, number, connection.user.id)
                    or snapshot[6] is not hub
                ):
                    raise ProtocolError("Odczytaj regułę ponownie przed zapisem")
                result = {
                    "configuration": await hub.client.write_rule(
                        address, number, message["configuration"], snapshot[5]
                    )
                }
        connection.send_result(message["id"], result)
    except (CloudError, TypeError, KeyError, ValueError, ProtocolError, OSError, TimeoutError) as error:
        connection.send_error(message["id"], "configuration_error", str(error) or "Przekroczono czas oczekiwania na odpowiedź")


@websocket_api.websocket_command({vol.Required("type"): "gryfsmart/system_entities"})
@websocket_api.async_response
async def system_entities_command(hass, connection, message):
    """Return registered channels without querying hardware on dashboard refresh."""
    state = hass.data.get(KEY)
    if not state:
        connection.send_error(message["id"], "not_ready", "Integracja nie jest gotowa")
        return
    connection.send_result(message["id"], system_entities(hass, state["entries"], connection.user))


@websocket_api.websocket_command({vol.Required("type"): "gryfsmart/refresh_names"})
@websocket_api.async_response
async def refresh_names_command(hass, connection, message):
    """Explicit, serialized EEPROM reads; never write names or configuration."""
    if not connection.user.is_admin:
        connection.send_error(message["id"], "unauthorized", "Odczyt nazw wymaga administratora")
        return
    state = hass.data.get(KEY)
    if not state or not state["entries"]:
        connection.send_error(message["id"], "not_ready", "Integracja nie jest gotowa")
        return
    if state["names_lock"].locked():
        connection.send_error(message["id"], "busy", "Odczyt nazw już trwa")
        return
    errors = []
    try:
        async with state["names_lock"], asyncio.timeout(120):
            for entry, hub in list(state["entries"].values()):
                if not hub.client.connected:
                    errors.append(f"{entry.title}: brak połączenia")
                    continue
                errors.extend(await hub.refresh_names())
        connection.send_result(message["id"], {"errors": errors})
    except (OSError, TimeoutError, ProtocolError) as error:
        connection.send_error(message["id"], "read_failed", f"Nie ukończono odczytu nazw: {error}")


@websocket_api.websocket_command({
    vol.Required("type"): "gryfsmart/names",
    vol.Required("action"): vol.In(["list", "import", "rename", "branches_preview", "branches_apply"]),
    vol.Optional("entry"): str,
    vol.Optional("project"): dict,
    vol.Optional("mapping"): dict,
    vol.Optional("token"): vol.All(str, vol.Length(min=32, max=32)),
    vol.Optional("module"): vol.All(int, vol.Range(min=1, max=35)),
    vol.Optional("channel"): vol.In([1, 2]),
    vol.Optional("name"): str,
})
@websocket_api.async_response
async def names_command(hass, connection, message):
    if not connection.user.is_admin:
        connection.send_error(message["id"], "unauthorized", "Zmiana nazw wymaga administratora")
        return
    state = hass.data.get(KEY)
    if not state or not state["entries"]:
        connection.send_error(message["id"], "not_ready", "Integracja nie jest gotowa")
        return
    try:
        action = message["action"]
        if action in ("branches_preview", "branches_apply"):
            result = await branches_command(hass, state, connection, message)
        elif action == "list":
            result = [{"entry": entry_id, "title": entry.title, "modules": [
                {"id": m.id, "model": m.model, "names": m.names, "thermostats": m.thermostats}
                for m in hub.client.modules.values()]
            } for entry_id, (entry, hub) in state["entries"].items()]
        else:
            _, hub = state["entries"][message["entry"]]
            if action == "import":
                updates = project_labels(message["project"], hub.client.modules)
            else:
                module = hub.client.modules[message["module"]]
                if not module.thermostats:
                    raise ProtocolError("Moduł nie ma regulatorów")
                updates = {str(module.id): {"model": module.model, "names": {
                    f"thermostat_{message['channel']}": name_value(message["name"])
                }}}
            await hub.save_names(updates)
            result = {"count": sum(len(record["names"]) for record in updates.values())}
        connection.send_result(message["id"], result)
    except (KeyError, ValueError, TypeError, ProtocolError, OSError) as error:
        connection.send_error(message["id"], "names_error", str(error))
