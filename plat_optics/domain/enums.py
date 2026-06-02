from enum import Enum


class CommandEncoding(str, Enum):
    ASCII = "ascii"
    HEX = "hex"
    DYNAMIC = "dynamic"


class DeviceConnectionState(str, Enum):
    DISCONNECTED = "disconnected"
    CONNECTED = "connected"
    ERROR = "error"

