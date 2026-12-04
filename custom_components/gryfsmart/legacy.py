"""Validate and preserve identifiers from the original GRYFSMART YAML driver."""

KINDS = ("light", "output", "cover", "input", "binary_sensor")
ALIASES = {"relay": "output", "switch": "output", "sensor": "input"}
CAPACITY = {"light": "outputs", "output": "outputs", "cover": "shutters",
            "input": "inputs", "binary_sensor": "inputs"}
BINARY_CLASSES = {"opening", "door", "garage_door", "heat", "light", "motion", "window",
                  "smoke", "sound", "power", "battery", "battery_charging", "co", "cold",
                  "connectivity", "gas", "lock", "moisture", "moving", "occupancy", "presence",
                  "problem", "running", "safety", "tamper", "update", "vibration"}


def validate_legacy(config):
    """Voluptuous-compatible callable returning a bounded, canonical YAML body.

    The YAML driver uses the configured name verbatim as its unique ID. Keep
    whitespace, case and accents intact so HA can reuse the existing registry.
    """
    if not isinstance(config, dict):
        raise ValueError("gryfsmart musi zawierać konfigurację YAML")
    unknown = set(config) - {"port", "module_count", *KINDS}
    if unknown:
        raise ValueError("Nieobsługiwane pola starej konfiguracji GRYFSMART: " + ", ".join(sorted(map(str, unknown))))
    port = config.get("port")
    if not isinstance(port, str) or not port.strip() or len(port) > 512 or any(char in port for char in "\0\r\n"):
        raise ValueError("Stara konfiguracja GRYFSMART wymaga prawidłowego pola port")
    count = config.get("module_count")
    if type(count) is not int or not 1 <= count <= 35:
        raise ValueError("module_count musi być liczbą 1-35")
    result = {"port": port, "module_count": count}
    for kind in KINDS:
        rows = config.get(kind, [])
        if not isinstance(rows, list) or len(rows) > 280:
            raise ValueError(f"Pole {kind} musi zawierać listę maksymalnie 280 encji")
        identifiers, names, validated = set(), set(), []
        for row in rows:
            allowed = {"id", "name"}
            if kind == "cover":
                allowed.add("time")
            if kind in ("output", "binary_sensor"):
                allowed.add("device_class")
            if not isinstance(row, dict) or set(row) - allowed:
                raise ValueError(f"Nieobsługiwane pola encji w {kind}")
            identifier, name = row.get("id"), row.get("name")
            if type(identifier) is not int:
                raise ValueError(f"ID encji {kind} musi być liczbą")
            module, channel = divmod(identifier, 10)
            if not 1 <= module <= count or not 1 <= channel <= (4 if kind == "cover" else 8):
                raise ValueError(f"ID {identifier} w {kind} nie wskazuje obsługiwanego modułu i kanału")
            if not isinstance(name, str) or not name.strip() or len(name) > 255 or any(ord(char) < 32 for char in name):
                raise ValueError(f"ID {identifier} w {kind} wymaga prawidłowej nazwy")
            if identifier in identifiers or name in names:
                raise ValueError(f"Powtórzony ID lub nazwa w {kind}: {identifier}, {name}")
            item = {"id": identifier, "name": name}
            if kind == "cover":
                duration = row.get("time")
                if type(duration) is not int or not 0 <= duration <= 65535:
                    raise ValueError(f"Roleta {identifier} wymaga pola time 0-65535")
                item["time"] = duration
            if "device_class" in row:
                classes = BINARY_CLASSES if kind == "binary_sensor" else {"switch", "outlet"}
                if not isinstance(row["device_class"], str) or row["device_class"] not in classes:
                    raise ValueError(f"Nieobsługiwana klasa urządzenia {kind}: {row['device_class']}")
                item["device_class"] = row["device_class"]
            identifiers.add(identifier)
            names.add(name)
            validated.append(item)
        result[kind] = validated
    return result


def legacy_settings(config):
    """Import YAML through one modern serial client, retaining legacy rows."""
    legacy = validate_legacy(config)
    return {"connection": "serial", "device": legacy["port"], "legacy": legacy}


def legacy_entity_config(hub, module, kind, channel):
    """Find the original identity for one module/channel, or return None."""
    kind = ALIASES.get(kind, kind)
    if kind not in KINDS:
        raise ValueError(f"Nieobsługiwany rodzaj starszej encji: {kind}")
    legacy = hub.client.settings.get("legacy", {})
    combined_id = module.id * 10 + channel
    row = next((row for row in legacy.get(kind, []) if row["id"] == combined_id), None)
    if row is None:
        return None
    return row | {"unique_id": row["name"], "module": module.id, "channel": channel,
                  "invert": kind == "binary_sensor"}


def validate_legacy_modules(settings, modules):
    """Reject rows which discovery cannot serve instead of losing entities."""
    for kind in KINDS:
        for row in settings.get("legacy", {}).get(kind, []):
            address, channel = divmod(row["id"], 10)
            module = modules.get(address)
            if module is None or channel > getattr(module, CAPACITY[kind]):
                raise ValueError(f"Nie wykryto kanału {kind} ID {row['id']} ({row['name']})")
