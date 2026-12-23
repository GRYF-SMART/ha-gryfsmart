"""Validated, model-aware rule snapshots and one-rule write plans."""

import copy

from .protocol import ProtocolError, checked, csv


def integer(value, low, high):
    if type(value) is not int or not low <= value <= high:
        raise ProtocolError(f"Wymagana liczba całkowita {low}-{high}")
    return value


def vector(values, count, low, high):
    if not isinstance(values, list) or len(values) != count:
        raise ProtocolError("Nieprawidłowa liczba pól reguły")
    return [integer(v, low, high) for v in values]


def shutter_action(module, action, value):
    if module is not None and module.old_shutter:
        return value == 0 and (
            action in (0, 1, 2, 3, 4, 9) or (action in (5, 6) and int(module.firmware) >= 2)
        )
    return (
        (action in (0, 1, 2, 3, 4, 5, 6, 9) and value == 0)
        or (action == 7 and 0 <= value <= 100)
        or (action in (8, 10) and 1 <= value <= 255)
    )


def _validate_pwm(values):
    action, percent, ramp = vector(values, 3, 0, 100)
    if action > 5 or ramp > 50 or (action < 4 and percent):
        raise ProtocolError("Nieprawidłowa akcja PWM lub rampa")


def validate(module, number, rule, modules):
    integer(number, 1, 16)
    if module.old or module.mini:
        raise ProtocolError("OLD nie udostępnia odczytu reguł; użyj GRYFEXPERT")
    if (
        not isinstance(rule, dict)
        or not {
            "enabled",
            "events",
            "actions",
            "positions",
            "slots",
            "pwm",
            "temperature",
        }.issubset(rule)
        or set(rule)
        - {
            "enabled",
            "events",
            "actions",
            "positions",
            "slots",
            "pwm",
            "temperature",
            "flags",
            "schedule",
            "led",
        }
    ):
        raise ProtocolError("Nieprawidłowa struktura reguły")
    r = copy.deepcopy(rule)
    integer(r["enabled"], 0, 1)
    vector(r["events"], module.inputs, 0, 15)
    count = module.shutters or module.outputs
    vector(r["actions"], count, 0, 10 if module.shutters else 3)
    vector(r["positions"], count, 0, 255)
    if any(
        not shutter_action(module, a, value) if module.shutters else value != 0
        for a, value in zip(r["actions"], r["positions"], strict=True)
    ):
        raise ProtocolError("Nieprawidłowa akcja lub parametr rolety dla tego modelu")
    if module.pwm:
        _validate_pwm(r["pwm"])
    elif r["pwm"] is not None:
        raise ProtocolError("Moduł nie ma lokalnego PWM")
    if module.led_channels:
        if not isinstance(r.get("led"), list) or len(r["led"]) != module.led_channels:
            raise ProtocolError("Reguła LED wymaga 12 kanałów PWM")
        for action in r["led"]:
            _validate_pwm(action)
    elif "led" in r:
        raise ProtocolError("Akcje LED wymagają modułu LED0812-STM")
    if module.thermostats:
        t = r["temperature"]
        if not isinstance(t, list) or len(t) != 7:
            raise ProtocolError("Nieprawidłowy wyzwalacz temperatury")
        for v, bounds in zip(
            t, [(0, 2), (0, 35), (1, 2), (0, 1), (-550, 1250), (1, 200), (0, 65535)], strict=True
        ):
            integer(v, *bounds)
        if t[0] == 2 and t[6] < 1:
            raise ProtocolError("Okres wyzwalania musi wynosić co najmniej 0,1 s")
    elif r["temperature"] is not None:
        raise ProtocolError("Moduł nie ma wyzwalacza temperatury")
    if not isinstance(r["slots"], list) or len(r["slots"]) != module.remote_slots:
        raise ProtocolError(f"Wymagane {module.remote_slots} sloty")
    targets = set()
    for slot in r["slots"]:
        if not isinstance(slot, dict) or set(slot) != {"target", "type", "data"}:
            raise ProtocolError("Nieprawidłowy slot")
        target, kind, data = slot["target"], slot["type"], slot["data"]
        integer(kind, 0, 7 if module.led_channels else 5 if module.old_shutter else 6)
        vector(data, [0, 8, 6, 8, 3, 4, 8, 4][kind], 0, 255)
        if not kind:
            if target != 0:
                raise ProtocolError("Pusty slot ma mieć ID 0")
            continue
        integer(target, 1, 35)
        if target == module.id and (kind < 5 or module.shutters or module.led_channels):
            raise ProtocolError("Do własnego modułu użyj akcji lokalnej")
        peer = modules.get(target)
        if kind == 1:
            if any(
                not shutter_action(peer, a, value)
                for a, value in zip(data[::2], data[1::2], strict=True)
            ) or (peer and not peer.shutters):
                raise ProtocolError("Nieprawidłowe sterowanie roletą")
        elif kind in (2, 3):
            if any(v > 3 for v in data) or (peer and (peer.shutters or peer.outputs != len(data))):
                raise ProtocolError("Nieprawidłowe sterowanie przekaźnikami")
        elif kind == 4:
            if (
                data[0] > 5
                or data[1] > 100
                or data[2] > 50
                or (data[0] < 4 and data[1])
                or (peer and not peer.pwm)
            ):
                raise ProtocolError("Nieprawidłowe sterowanie PWM")
        elif kind == 7:
            if not peer or not peer.led_channels or not 1 <= data[0] <= peer.led_channels:
                raise ProtocolError("Cel musi być innym modułem LED, kanał 1-12")
            _validate_pwm(data[1:])
        elif kind == 6:

            def supported(m, mode=data[1]):
                return m and m.timed(mode)

            if not (module.led_channels or supported(module)) or not supported(peer):
                raise ProtocolError(
                    "Włącz po czasie wymaga R0806T FW35 w module reguły i celu"
                    if data[1] == 3
                    else "Nowe timery wymagają R0808/R0806T FW33 w module reguły i celu"
                )
            if (
                not 1 <= data[0] <= peer.outputs
                or data[1] not in (1, 2, 3)
                or data[6] > 1
                or data[7]
                or (data[1] != 2 and (data[4] or data[5]))
                or (data[1] == 2 and not (data[4] or data[5]))
            ):
                raise ProtocolError("Nieprawidłowy timer z opóźnieniem")
            if target != module.id and any(
                m.id not in (target, module.id)
                and not m.transparent
                and not supported(m)
                and (
                    not module.position
                    or not peer.position
                    or not m.position
                    or min(module.position, peer.position)
                    < m.position
                    < max(module.position, peer.position)
                )
                for m in modules.values()
            ):
                raise ProtocolError(
                    "Włącz po czasie wymaga R0806T FW35 na całej drodze do celu; użyj timera lokalnego"
                    if data[1] == 3
                    else "Zdalny timer wymaga R0808/R0806T FW33 na całej drodze do celu; użyj timera lokalnego w module docelowym"
                )
        elif (
            data[0] < 1
            or data[0] > (peer.outputs if peer else 8)
            or data[3] > 1
            or (peer and peer.shutters)
        ):
            raise ProtocolError("Nieprawidłowy impuls czasowy")
        key = (target, kind, data[0]) if kind == 7 else (target, kind == 4)
        if key in targets:
            raise ProtocolError("Powtórzony cel slotu; połącz akcje w jednym slocie")
        targets.add(key)
    if "flags" in r:
        if not module.flags:
            raise ProtocolError("Ten firmware nie obsługuje warunków flag")
        vector(r["flags"], 15, 0, 8)
        mode, conditions = r["flags"][0], r["flags"][1:7]
        used = [conditions[i] for i in range(0, 6, 2) if conditions[i]]
        if (
            mode > 2
            or ((mode == 0) != (len(used) == 0))
            or len(set(used)) != len(used)
            or any(
                conditions[i] > 1 or (not conditions[i - 1] and conditions[i]) for i in (1, 3, 5)
            )
            or any(x > 3 for x in r["flags"][7:])
        ):
            raise ProtocolError("Nieprawidłowe warunki lub akcje flag")
    if "schedule" in r:
        if not module.stm or int(module.firmware) < 4:
            raise ProtocolError("Harmonogram wymaga R0808 STM FW4")
        from .commands import validate_schedule

        validate_schedule(r["schedule"])
    return r


def vacant(rule):
    """Only a validated, unused slot may be offered for a new input."""
    return (
        not rule["enabled"]
        and not any(rule["events"] + rule["actions"] + rule["positions"])
        and not any(slot["type"] or slot["target"] or any(slot["data"]) for slot in rule["slots"])
        and not any(rule["pwm"] or [])
        and not any(any(row) for row in rule.get("led", []))
        and not any(rule.get("flags", []))
        and rule["temperature"] in (None, [0, 0, 1, 1, 220, 5, 20])
        and rule.get("schedule") in (None, [0] * 9 + [720])
    )


def rule_command(module, number, r, enabled=None):
    values = [module.id, number, r["enabled"] if enabled is None else enabled, *r["events"]]
    for action, position in zip(r["actions"], r["positions"], strict=True):
        values.append(action)
        if module.shutters:
            values.append(position)
    if module.led_channels:
        values.extend([0] * 8)
    return csv("Rule", *values)


def write_plan(module, number, r, baseline=None):
    commands = [rule_command(module, number, r, 0), csv("RuleRemote", module.id, number, 0, 0, 0)]
    for index, slot in enumerate(r["slots"], 1):
        kind, target, data = slot["type"], slot["target"], slot["data"]
        if kind == 5 and not module.led_channels:
            commands.append(
                "AT+RulePulse="
                + ",".join(
                    map(
                        str,
                        (
                            module.id,
                            number,
                            index,
                            target,
                            data[0],
                            data[1] | data[2] << 8,
                            data[3],
                        ),
                    )
                )
            )
        elif kind:
            commands.append(csv("RuleRemote", module.id, number, index, target, kind, *data))
    if module.led_channels:
        commands.append(csv("RulePWM", module.id, number, 0, *(v for row in r["led"] for v in row)))
    if module.pwm:
        commands.append(csv("RulePWM", module.id, number, *r["pwm"]))
    if module.thermostats:
        commands.append(csv("RuleTemp", module.id, number, *r["temperature"]))
    if "flags" in r:
        commands.append(csv("RuleFlags", module.id, number, *r["flags"]))
    if "schedule" in r:
        commands.append(csv("RuleTime", module.id, number, *r["schedule"]))
    commands.append(rule_command(module, number, r))
    if baseline is not None:
        sections = {"RuleRemote": "slots", "RulePulse": "slots",
                    "RulePWM": "led" if module.led_channels else "pwm",
                    "RuleTemp": "temperature", "RuleFlags": "flags", "RuleTime": "schedule"}

        def changed(command):
            key = sections.get(command[3:].split("=")[0])
            return key is None or r.get(key) != baseline.get(key)

        commands = [command for command in commands if changed(command)]
    return commands


async def read_rule(client, module, number):
    integer(number, 1, 16)
    if module.old or module.mini:
        raise ProtocolError("OLD nie udostępnia odczytu reguł")

    async def get(name, *args):
        prefix = f"{name}={module.id},{number}," + (f"{args[0]}," if name == "RuleRemote" else "")
        line = await client.request(
            csv("Get" + name, module.id, number, *args), lambda s: s.startswith(prefix)
        )
        values = checked(line.split("=", 1)[1], limit=40 if name == "RulePWM" and module.led_channels else 24)
        return values[2:]

    values = await get("Rule")
    count = module.shutters or module.outputs
    if module.led_channels:
        if values[1 + module.inputs:] != [0] * 8:
            raise ProtocolError("Nieprawidłowe pola zarezerwowane Rule LED")
        values = values[:1 + module.inputs]
    if len(values) != 1 + module.inputs + count * (2 if module.shutters else 1):
        raise ProtocolError("Nieprawidłowa odpowiedź Rule")
    local = values[1 + module.inputs :]
    result = {
        "enabled": values[0],
        "events": values[1 : 1 + module.inputs],
        "actions": local[::2] if module.shutters else local,
        "positions": local[1::2] if module.shutters else [0] * count,
        "slots": [],
        "pwm": None,
        "temperature": None,
    }
    for index in range(1, module.remote_slots + 1):
        v = await get("RuleRemote", index)
        if len(v) < 3 or v[0] != index:
            raise ProtocolError("Nieprawidłowa odpowiedź slotu")
        result["slots"].append({"target": v[1], "type": v[2], "data": v[3:]})
    if module.led_channels:
        pwm = await get("RulePWM", 0)
        if len(pwm) != 1 + 3 * module.led_channels or pwm[0] != 0:
            raise ProtocolError("Niepełna odpowiedź RulePWM LED")
        result["led"] = [pwm[i:i+3] for i in range(1, len(pwm), 3)]
    if module.pwm:
        result["pwm"] = await get("RulePWM")
    if module.thermostats:
        result["temperature"] = await get("RuleTemp")
    if module.flags:
        result["flags"] = await get("RuleFlags")
    if module.stm and int(module.firmware) >= 4:
        result["schedule"] = await get("RuleTime")
    return validate(module, number, result, client.modules)
