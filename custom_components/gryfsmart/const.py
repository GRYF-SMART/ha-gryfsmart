"""Constants shared by the integration and the wire protocol."""

DOMAIN = "gryfsmart"
VERSION = "0.3.27"
DEFAULT_PORT = 5000
BAUDRATE = 115200
TIMEOUT = 2.0
PLATFORMS = ["binary_sensor", "switch", "light", "cover", "sensor", "event", "climate", "button", "number"]

MINI_MODELS = ("ETH-Mini-0404T", "ETH-Mini-GATE", "ETH-Mini-4T")

# inputs, relay outputs, shutters, temperature channels, minimum firmware
PROFILES = {
    "ETH0606T": (6, 6, 0, 5, 25),
    "R0808": (8, 8, 0, 2, 25),
    "R0806T": (8, 6, 0, 2, 27),
    "S0804-OLD-1284": (8, 0, 4, 0, 42),
    "S0804": (8, 0, 4, 0, 27),
    "R0806T-OLD": (8, 6, 0, 0, 4),
    "S0804-OLD": (8, 0, 4, 0, 1),
    "R0808-STM": (8, 8, 0, 2, 1),
    "LED0812-STM": (8, 0, 0, 0, 1),
    "ETH-Mini-GATE": (0, 0, 0, 0, 1),
    "ETH-Mini-4T": (0, 4, 0, 4, 1),
    "ETH-Mini-0404T": (0, 4, 0, 4, 10),
}

# First releases verified with destination-first, model-independent forwarding.
TRANSPARENT_FIRMWARE = {
    "LED0812-STM": 1,
    "ETH0606T": 37, "R0808": 38, "R0806T": 39, "S0804": 39, "S0804-OLD-1284": 42,
    "R0806T-OLD": 11, "S0804-OLD": 2, "R0808-STM": 4, "ETH-Mini-GATE": 4,
    "ETH-Mini-4T": 1, "ETH-Mini-0404T": 10,
}
