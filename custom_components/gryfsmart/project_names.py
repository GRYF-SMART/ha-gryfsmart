"""Validated project labels, separate from any hardware configuration."""

import unicodedata

from .names import POLISH, keys
from .protocol import ProtocolError


def name_value(value, max_length=18):
    if not isinstance(value, str):
        raise ProtocolError("Nazwa musi być tekstem")
    value = unicodedata.normalize("NFC", value)
    if len(value) > max_length or any(not (32 <= ord(c) <= 126 or c in POLISH) for c in value):
        raise ProtocolError(f"Nazwa: maks. {max_length} znaków, polskie litery i znaki ASCII")
    return value


def project_fields(item):
    """Read Windows JSON properties case-insensitively without shadowing a field."""
    if not isinstance(item, dict) or not all(isinstance(k, str) for k in item):
        raise ProtocolError("Nieprawidłowy obiekt w projekcie")
    fields = {k.lower(): v for k, v in item.items()}
    if len(fields) != len(item):
        raise ProtocolError("Powtórzone pole w projekcie")
    return fields


def project_labels(project, modules):
    """Match ID + model; never apply relays, rules or thermostat settings."""
    if not isinstance(project, dict):
        raise ProtocolError("Nieprawidłowy plik projektu")
    project = project_fields(project)
    devices = project.get("devices")
    if not isinstance(devices, list) or not 1 <= len(devices) <= 35:
        raise ProtocolError("Projekt musi zawierać 1-35 modułów")
    room_map = None
    if "roomgroups" in project:
        rooms = project["roomgroups"]
        if not isinstance(rooms, list) or len(rooms) > 500:
            raise ProtocolError("Nieprawidłowa lista pomieszczeń")
        room_map = {}
        for room in rooms:
            if not isinstance(room, dict):
                raise ProtocolError("Nieprawidłowe pomieszczenie")
            room = project_fields(room)
            rid, title, icon = room.get("id"), room.get("name"), room.get("icon", "🏠")
            if (not isinstance(rid, str) or not 1 <= len(rid) <= 80 or rid in room_map
                    or not isinstance(title, str) or not title.strip() or len(title) > 60
                    or not isinstance(icon, str) or len(icon) > 32):
                raise ProtocolError("Nieprawidłowe ID, nazwa lub ikona pomieszczenia")
            room_map[rid] = {"id": rid, "name": title.strip(), "icon": icon}
    result = {}
    for device in devices:
        if not isinstance(device, dict):
            raise ProtocolError("Nieprawidłowy moduł projektu")
        device = project_fields(device)
        address = device.get("id")
        if type(address) is not int or address not in modules or str(address) in result:
            raise ProtocolError("Nieznany lub powtórzony ID w projekcie — wybierz właściwą instalację")
        module = modules[address]
        if not module.labels_match(device.get("model")):
            raise ProtocolError(f"ID {address}: model z projektu nie pasuje do instalacji")
        labels = {}
        output_type = "led" if module.led_channels else "cover" if module.shutters else "relay"
        channels = module.led_channels or module.shutters or module.outputs
        for field, prefix, count in (
            ("inputnames", "input", module.inputs),
            ("outputnames", output_type, channels),
            ("regulatornames", "thermostat", module.thermostats),
            ("temperaturenames", "temperature", module.temperatures),
        ):
            if field not in device:
                continue  # Older project versions did not store optional labels.
            values = device[field]
            if not isinstance(values, list) or len(values) != count:
                raise ProtocolError(f"ID {address}: nieprawidłowa liczba nazw {field}")
            labels.update({f"{prefix}_{n}": name_value(v, 100) for n, v in enumerate(values, 1)})
        if "name" in device:
            labels["module"] = name_value(device["name"], 100)
        if module.pwm and "pwmname" in device:
            labels["pwm"] = name_value(device["pwmname"], 100)
        result[str(address)] = {"model": module.model, "names": labels}
        if room_map is not None:
            groups = {}
            for field, prefix, count in (
                ("inputgroups", "input", module.inputs),
                ("outputgroups", output_type, channels),
                ("thermostatgroups", "thermostat", module.thermostats),
            ):
                assignments = device.get(field)
                if assignments is None:
                    continue
                if not isinstance(assignments, dict):
                    raise ProtocolError("Nieprawidłowe przypisanie grup")
                for channel, rid in assignments.items():
                    if (str(channel) not in {str(n) for n in range(1, count + 1)}
                            or not isinstance(rid, str) or rid not in room_map):
                        raise ProtocolError("Nieznane pomieszczenie lub kanał")
                    groups[f"{prefix}_{channel}"] = room_map[rid]
            rid = device.get("pwmgroup")
            if rid:
                if not module.pwm or not isinstance(rid, str) or rid not in room_map:
                    raise ProtocolError("Nieprawidłowa grupa PWM")
                groups["pwm"] = room_map[rid]
            result[str(address)]["groups"] = groups
    return result


def apply_labels(modules, settings):
    for address, module in modules.items():
        record = settings.get(str(address), {})
        if module.labels_match(record.get("model")):
            # Some sensor labels live only in projects, without EEPROM name slots.
            allowed = set(keys(module)) | {f"temperature_{n}" for n in range(1, module.temperatures + 1)}
            module.names.update({k: v for k, v in record.get("names", {}).items() if k in allowed})
