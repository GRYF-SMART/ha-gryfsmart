"""Map one GRYFEXPERT JSON rule to HA wire fields without changing the project."""

import copy
import unicodedata
from decimal import Decimal, InvalidOperation

from . import rules
from .protocol import ProtocolError

_MISSING = object()
_TEMPERATURE = ("mode", "source", "sensor", "direction", "threshold", "hysteresis", "period")
_TEMP_DEFAULTS = (0, 0, 1, 1, 220, 5, 20)
_SCHEDULE = ("mode", "event", "weekdays", "year", "month", "day", "hour", "minute", "second", "offsetMinutes")
_SLOT_LENGTHS = (0, 8, 6, 8, 3, 4, 8, 4)
_PWM = ("action", "percent", "rampTicks")


def _view(value):
    if not isinstance(value, dict) or any(not isinstance(key, str) for key in value):
        raise ProtocolError("Nieprawidłowy obiekt projektu")
    result = {key.lower(): key for key in value}
    if len(result) != len(value):
        raise ProtocolError("Powtórzone pole projektu o różnej wielkości liter")
    return result


def _get(value, key, default=_MISSING):
    original = _view(value).get(key.lower())
    if original is not None:
        return value[original]
    if default is _MISSING:
        raise ProtocolError(f"Brak pola projektu: {key}")
    return default


def _put(value, key, data):
    value[_view(value).get(key.lower(), key)] = data


def _object(value, key):
    result = _get(value, key, {})
    _view(result)
    return result


def _bool(value):
    if type(value) is not bool:
        raise ProtocolError("W projekcie wymagana jest wartość logiczna")
    return value


def _title(value):
    if not isinstance(value, str) or len(value) > 100 or any(unicodedata.category(c).startswith("C") for c in value):
        raise ProtocolError("Nazwa reguły: maks. 100 znaków bez znaków sterujących")
    return value


def _target(project, modules, module_id, number):
    rules.integer(module_id, 1, 35)
    rules.integer(number, 1, 16)
    devices = _get(project, "devices")
    if not isinstance(devices, list) or not 1 <= len(devices) <= 35:
        raise ProtocolError("Projekt musi zawierać 1-35 modułów")
    target, seen = None, set()
    for device in devices:
        address = rules.integer(_get(device, "id"), 1, 35)
        if address in seen:
            raise ProtocolError("Powtórzony ID modułu w projekcie")
        seen.add(address)
        if address == module_id:
            target = device
    module = modules.get(module_id)
    if target is None or module is None or _get(target, "model") != module.model:
        raise ProtocolError("ID lub model modułu projektu nie pasuje do instalacji HA")
    configuration = _object(target, "configuration")
    entries = _get(configuration, "rules")
    if not isinstance(entries, list) or len(entries) != 16:
        raise ProtocolError("Konfiguracja projektu musi mieć dokładnie 16 reguł")
    entry = entries[number - 1]
    _view(entry)
    return module, target, entry


def _tenths(value):
    if type(value) not in (int, float):
        raise ProtocolError("Nieprawidłowa dziesiętna wartość temperatury")
    try:
        result = Decimal(str(value)) * 10
        if not result.is_finite() or result != result.to_integral_value():
            raise ValueError
        return int(result)
    except (InvalidOperation, ValueError, OverflowError) as error:
        raise ProtocolError("Temperatura i czas muszą mieć dokładność 0,1") from error


def _temperature(value):
    result = [_get(value, key, default) for key, default in zip(_TEMPERATURE, _TEMP_DEFAULTS, strict=True)]
    for index, field in ((4, "celsius"), (5, "hysteresisCelsius"), (6, "repeatSeconds")):
        if field.lower() not in _view(value):
            continue
        alias = _get(value, field)
        ticks = _tenths(alias)
        if _TEMPERATURE[index] in _view(value):
            if ticks != result[index]:
                raise ProtocolError("Sprzeczne pola temperatury w projekcie")
        else:
            result[index] = ticks
    # C# validates Period even with Mode=0; preserve an invalid legacy draft by
    # refusing the edit rather than emitting a project GRYFEXPERT cannot load.
    rules.integer(result[6], 1, 65535)
    return result


def _flags(value):
    conditions = _get(value, "conditions", [])
    if not isinstance(conditions, list) or len(conditions) > 3:
        raise ProtocolError("Projekt może mieć do trzech warunków flag")
    result = [rules.integer(_get(value, "mode", 0), 0, 2)]
    for condition in conditions:
        result.extend([rules.integer(_get(condition, "number", 1), 1, 8), int(_bool(_get(condition, "on", True)))])
    result.extend([0] * (7 - len(result)))
    result.extend(rules.vector(_get(value, "actions", [0] * 8), 8, 0, 3))
    return result


def _wire(module, entry):
    count = module.shutters or module.outputs
    result = {
        "enabled": int(_bool(_get(entry, "enabled", False))),
        "events": copy.deepcopy(_get(entry, "events")),
        "actions": copy.deepcopy(_get(entry, "localActions")),
        "positions": copy.deepcopy(_get(entry, "localPercent", [0] * count)),
        "slots": [], "pwm": None, "temperature": None,
    }
    slots = _get(entry, "slots")
    if not isinstance(slots, list) or len(slots) != module.remote_slots:
        raise ProtocolError("Nieprawidłowa liczba slotów projektu")
    for slot in slots:
        kind = rules.integer(_get(slot, "type", 0), 0, 7 if module.led_channels else 6)
        data = rules.vector(_get(slot, "data", [0] * 8), 8, 0, 255)
        length = _SLOT_LENGTHS[kind]
        if any(data[length:]):
            raise ProtocolError("Nieużywany koniec danych slotu zawiera niezerowe wartości")
        result["slots"].append({"target": rules.integer(_get(slot, "targetId", 0), 0, 35), "type": kind, "data": data[:length]})
    pwm = _object(entry, "pwm")
    p = [_get(pwm, key, 0) for key in ("action", "percent", "rampTicks")]
    led = _get(entry, "ledActions", None)
    if module.led_channels:
        if not isinstance(led, list) or len(led) != module.led_channels or any(p) or _get(entry, "basicProgram", 0):
            raise ProtocolError("Nieprawidłowa konfiguracja LED w projekcie")
        result["led"] = [[_get(row, key, 0) for key in _PWM] for row in led]
    elif led is not None:
        raise ProtocolError("Akcje LED w niezgodnym module")
    if module.pwm:
        result["pwm"] = p
    elif p[0] != 0:
        raise ProtocolError("Ten model HA nie obsługuje lokalnego PWM projektu")
    temperature = _object(entry, "temperature")
    if module.thermostats:
        result["temperature"] = _temperature(temperature)
    elif _get(temperature, "mode", 0) != 0:
        raise ProtocolError("Ten model HA nie obsługuje wyzwalacza temperatury projektu")
    flags = _flags(_object(entry, "flags"))
    if module.flags:
        result["flags"] = flags
    elif any(flags):
        raise ProtocolError("Ten firmware HA nie obsługuje flag projektu")
    schedule = _object(entry, "schedule")
    s = [_get(schedule, key, 0) for key in _SCHEDULE]
    s[-1] = rules.integer(s[-1], -720, 720) + 720
    if module.stm and int(module.firmware) >= 4:
        result["schedule"] = s
    elif s[0] != 0:
        raise ProtocolError("Ten model HA nie obsługuje harmonogramu projektu")
    return result


def _empty(entry, wire):
    # Named drafts and future fields also occupy a slot; never replace them
    # while presenting the operation as adding a new rule.
    known = {"name", "enabled", "events", "localactions", "localpercent", "slots", "pwm", "temperature", "flags", "schedule", "basicprogram", "ledactions"}
    return (not _get(entry, "name", "") and not _get(entry, "basicProgram", 0)
            and not (set(_view(entry)) - known) and not wire["enabled"]
            and not any(wire["events"] + wire["actions"] + wire["positions"])
            and not any(slot["type"] for slot in wire["slots"])
            and not any(row[0] for row in wire.get("led", []))
            and not (wire["pwm"] or [0])[0] and not (wire["temperature"] or [0])[0]
            and not any(wire.get("flags", [])) and not (wire.get("schedule") or [0])[0])


def first_vacant(project, modules, module_id):
    """Inspect only the selected project's revision, without opening edit sessions."""
    for number in range(1, 17):
        module, _, entry = _target(project, modules, module_id, number)
        wire = rules.validate(module, number, _wire(module, entry), modules)
        if _empty(entry, wire) and rules.vacant(wire):
            return number
    raise ProtocolError("Brak wolnej reguły w projekcie dla tego modułu")


def read_rule(project, modules, module_id, number, *, new=False):
    """Return editable wire values; never normalize or modify the source JSON."""
    module, _, entry = _target(project, modules, module_id, number)
    configuration = rules.validate(module, number, _wire(module, entry), modules)
    if new and not _empty(entry, configuration):
        raise ProtocolError("Nową regułę można dodać tylko w pustej pozycji")
    return {"configuration": configuration, "name": _title(_get(entry, "name", ""))}


def _patch(value, fields, values):
    for field, new in zip(fields, values, strict=True):
        _put(value, field, copy.deepcopy(new))


def replace_rule(project, modules, module_id, number, configuration, name):
    """Copy the full project and replace only this rule's editable known fields."""
    original = read_rule(project, modules, module_id, number)
    module, _, _ = _target(project, modules, module_id, number)
    value = rules.validate(module, number, configuration, modules)
    title = _title(name)
    result = copy.deepcopy(project)
    _, _, entry = _target(result, modules, module_id, number)
    _patch(entry, ("name", "enabled", "events", "localActions", "localPercent"),
           (title, bool(value["enabled"]), value["events"], value["actions"], value["positions"]))
    for slot, data in zip(_get(entry, "slots"), value["slots"], strict=True):
        _patch(slot, ("targetId", "type", "data"),
               (data["target"], data["type"], data["data"] + [0] * (8 - len(data["data"]))))
    if "led" in value:
        for action, row in zip(_get(entry, "ledActions"), value["led"], strict=True):
            _patch(action, _PWM, row)
    if value["pwm"] is not None:
        pwm = copy.deepcopy(_object(entry, "pwm"))
        _patch(pwm, ("action", "percent", "rampTicks"), value["pwm"])
        _put(entry, "pwm", pwm)
    if value["temperature"] is not None:
        temperature = copy.deepcopy(_object(entry, "temperature"))
        _patch(temperature, _TEMPERATURE, value["temperature"])
        # C# serializes these writable decimal aliases as well. A stale alias
        # would undo a changed integer field when GRYFEXPERT deserializes JSON.
        for index, field in ((4, "celsius"), (5, "hysteresisCelsius"), (6, "repeatSeconds")):
            if field.lower() in _view(temperature):
                _put(temperature, field, value["temperature"][index] / 10)
        _put(entry, "temperature", temperature)
    if "flags" in value:
        flags = copy.deepcopy(_object(entry, "flags"))
        conditions, old = [], _get(flags, "conditions", [])
        ended = False
        for index in range(3):
            flag, on = value["flags"][1 + index * 2:3 + index * 2]
            if not flag:
                ended = True
                continue
            if ended:
                raise ProtocolError("Warunki flag muszą wypełniać kolejne pozycje")
            condition = copy.deepcopy(old[index]) if index < len(old) else {}
            _patch(condition, ("number", "on"), (flag, bool(on)))
            conditions.append(condition)
        if any(set(_view(condition)) - {"number", "on"} for condition in old[len(conditions):]):
            raise ProtocolError("Usunięty warunek flagi zawiera dodatkowe dane projektu")
        _patch(flags, ("mode", "conditions", "actions"), (value["flags"][0], conditions, value["flags"][7:]))
        _put(entry, "flags", flags)
    if "schedule" in value:
        schedule = copy.deepcopy(_object(entry, "schedule"))
        data = value["schedule"][:]
        data[-1] -= 720
        _patch(schedule, _SCHEDULE, data)
        _put(entry, "schedule", schedule)
    # Keep options omitted by an editor rather than resetting hidden features.
    expected = original["configuration"] | value
    if read_rule(result, modules, module_id, number)["configuration"] != expected:
        raise ProtocolError("Projekt nie zachowuje znaczenia reguły po konwersji")
    return result
