"""Shared application command catalog; service operations stay in dedicated sessions."""

import datetime
import json
import re
from pathlib import Path

from .protocol import ProtocolError, crc16

CATALOG = json.loads(Path(__file__).with_name("command_catalog.json").read_text(encoding="utf-8"))


def validate_schedule(values):
    if not isinstance(values, list) or len(values) != 10 or any(type(v) is not int for v in values):
        raise ProtocolError("Harmonogram wymaga 10 liczb całkowitych")
    mode, event, days, year, month, day, hour, minute, second, offset = values
    if not (
        0 <= mode <= 3
        and 0 <= event <= 2
        and 0 <= days <= 127
        and 0 <= hour <= 23
        and 0 <= minute <= 59
        and 0 <= second <= 59
        and 0 <= offset <= 1440
    ):
        raise ProtocolError("Harmonogram: wartość poza zakresem")
    if mode == 0:
        if values != [0] * 9 + [720]:
            raise ProtocolError("Wyłączony harmonogram: pola 0, przesunięcie 720")
        return
    if (mode == 2 and not days) or (mode != 2 and days):
        raise ProtocolError("Maska dni jest wymagana tylko w trybie tygodniowym")
    if mode == 3:
        try:
            datetime.date(year, month, day)
        except ValueError as error:
            raise ProtocolError("Nieprawidłowa data harmonogramu") from error
        if not 2000 <= year <= 2099:
            raise ProtocolError("Rok musi być w zakresie 2000-2099")
    elif year or month or day:
        raise ProtocolError("Data musi być zerowa poza trybem jednej daty")
    if (event and (hour or minute or second)) or (not event and offset != 720):
        raise ProtocolError(
            "Zdarzenie słoneczne wymaga zerowej godziny; godzina wymaga przesunięcia 720"
        )


def build(module, name, parameters):
    spec = CATALOG["commands"].get(name)
    model = "ETH-Mini-0404T" if module.mini_io else module.model
    if spec is None or model not in spec["models"]:
        raise ProtocolError(f"{name}: komenda niedostępna dla {module.model}")
    minimum = spec.get("minimum", {}).get(model, CATALOG["current_firmware"][model])
    if not module.mini_io and int(module.firmware) < minimum:
        raise ProtocolError("Zaawansowane komendy wymagają aktualnej wersji firmware z katalogu")
    if (
        not isinstance(parameters, list)
        or not spec["parameters"][0] <= len(parameters) <= spec["parameters"][1]
    ):
        raise ProtocolError("Nieprawidłowa liczba parametrów; nie podawaj ID ani sumy kontrolnej")
    if name == "NameSet":
        if (
            type(parameters[0]) is not int
            or not 0 <= parameters[0] <= 31
            or not isinstance(parameters[1], str)
            or not re.fullmatch(r"(?:[0-9A-Fa-f]{2}){0,18}", parameters[1])
        ):
            raise ProtocolError("NameSet: numer etykiety i maksymalnie 18 bajtów HEX")
        parameters = [parameters[0], parameters[1].upper()]
    elif any(type(v) is not int or not -2147483648 <= v <= 4294967295 for v in parameters):
        raise ProtocolError("Parametry muszą być liczbami całkowitymi")
    if name == "SetOut" and (
        len(parameters) != module.outputs or any(action not in range(4) for action in parameters)
    ):
        raise ProtocolError("SetOut wymaga jednej akcji od 0 do 3 na każde wyjście")
    if name == "ReadTemp" and not 1 <= parameters[0] <= module.temperatures:
        raise ProtocolError("Nieprawidłowy numer czujnika temperatury")
    if name == "Pulse" and module.mini_io and (
        not 1 <= parameters[0] <= 4 or not 0 <= parameters[1] <= 65535
        or (len(parameters) == 3 and parameters[2] not in (0, 1))
    ):
        raise ProtocolError("Nieprawidłowe wyjście, czas impulsu lub opcja restartu")
    if name == "RuleTime":
        validate_schedule(parameters[1:])
    if (
        name == "RolAct"
        and module.old_shutter
        and (parameters[1] not in (0, 1, 2, 3, 4, 5, 6, 9) or parameters[2])
    ):
        raise ProtocolError("S0804-OLD nie obsługuje pozycji procentowej ani ruchu na zadany czas")
    if name == "Timed" and parameters[1] == 3 and not module.timed(3):
        raise ProtocolError("Włącz po czasie wymaga R0806T FW35+")
    fields = [module.id, *parameters]
    body = ",".join(map(str, fields))
    if spec["checksum"] == "crc16":
        body += f",{crc16(body):04X}"
    elif spec["checksum"] in ("sum", "sum16"):
        total = sum(fields)
        body += f",{total & 65535 if spec['checksum'] == 'sum16' else total}"
    command = f"AT+{name}={body}"
    if len(command.encode("ascii")) > 199:
        raise ProtocolError("Komenda przekracza limit magistrali: 199 bajtów")
    return command, spec
