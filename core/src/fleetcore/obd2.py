"""OBD-II (SAE J1979 / ISO 15765-4) decoding for light vehicles and pickups.

Handles mode 01 live data, supported-PID discovery bitmaps, mode 03 trouble codes,
mode 09 VIN and ISO-TP (ISO 15765-2) reassembly of multi-frame responses. The
tracker polls at a low rate and only *reads*; nothing here writes to the vehicle.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field

MODE01_RESPONSE = 0x41
MODE03_RESPONSE = 0x43
MODE09_RESPONSE = 0x49


@dataclass(frozen=True, slots=True)
class Pid:
    pid: int
    name: str
    unit: str
    nbytes: int
    formula: Callable[[bytes], float]


def _u16(d: bytes) -> int:
    return (d[0] << 8) | d[1]


MODE01_PIDS: dict[int, Pid] = {
    p.pid: p
    for p in (
        Pid(0x04, "engine_load_pct", "%", 1, lambda d: d[0] * 100 / 255),
        Pid(0x05, "coolant_temp", "degC", 1, lambda d: d[0] - 40),
        Pid(0x0C, "engine_speed", "rpm", 2, lambda d: _u16(d) / 4),
        Pid(0x0D, "vehicle_speed", "km/h", 1, lambda d: d[0]),
        Pid(0x11, "throttle_position_pct", "%", 1, lambda d: d[0] * 100 / 255),
        Pid(0x1F, "run_time_since_start", "s", 2, lambda d: _u16(d)),
        Pid(0x2F, "fuel_level_pct", "%", 1, lambda d: d[0] * 100 / 255),
        Pid(0x42, "control_module_voltage", "V", 2, lambda d: _u16(d) / 1000),
        Pid(0x5E, "engine_fuel_rate", "L/h", 2, lambda d: _u16(d) / 20),
        Pid(0xA6, "odometer", "km", 4, lambda d: int.from_bytes(d[:4], "big") / 10),
    )
}

SUPPORTED_PID_QUERIES = (0x00, 0x20, 0x40, 0x60, 0x80, 0xA0, 0xC0)


@dataclass(frozen=True, slots=True)
class Reading:
    pid: int
    name: str
    value: float
    unit: str


@dataclass(frozen=True, slots=True)
class MonitorStatus:
    mil_on: bool
    dtc_count: int


def parse_hex(text: str) -> bytes:
    """Parse an ELM327-style response such as ``"41 0C 1A F8"``."""
    return bytes.fromhex(text.replace(" ", "").replace(":", ""))


def decode_mode01(response: bytes) -> Reading | MonitorStatus | frozenset[int]:
    """Decode one mode 01 response (``0x41 PID A B ...``)."""
    if len(response) < 3 or response[0] != MODE01_RESPONSE:
        raise ValueError("not a mode 01 positive response")
    pid, data = response[1], response[2:]
    if pid in SUPPORTED_PID_QUERIES:
        return supported_pids(pid, data)
    if pid == 0x01:
        if len(data) < 4:
            raise ValueError("PID 0x01 needs 4 data bytes")
        return MonitorStatus(mil_on=bool(data[0] & 0x80), dtc_count=data[0] & 0x7F)
    spec = MODE01_PIDS.get(pid)
    if spec is None:
        raise KeyError(f"PID {pid:#04x} not supported by this decoder")
    if len(data) < spec.nbytes:
        raise ValueError(f"PID {pid:#04x} needs {spec.nbytes} data bytes")
    return Reading(pid, spec.name, round(spec.formula(data), 3), spec.unit)


def supported_pids(base: int, data: bytes) -> frozenset[int]:
    """Bitmap A7..D0 => PIDs base+1 .. base+32 (J1979 supported-PID discovery)."""
    if len(data) < 4:
        raise ValueError("supported-PID bitmap needs 4 bytes")
    bits = int.from_bytes(data[:4], "big")
    return frozenset(base + i + 1 for i in range(32) if bits & (1 << (31 - i)))


def discover_pids(responses: Iterable[bytes]) -> frozenset[int]:
    """Merge the 0x00/0x20/... bitmaps; the caller stops polling when bit 0x20 of a
    block (the "next block supported" flag) is clear."""
    found: set[int] = set()
    for r in responses:
        result = decode_mode01(r)
        if not isinstance(result, frozenset):
            raise ValueError("expected a supported-PID response")
        found |= result
    return frozenset(p for p in found if p not in SUPPORTED_PID_QUERIES)


_DTC_LETTER = "PCBU"


def decode_dtc(two_bytes: bytes) -> str:
    """``0x01 0x33`` -> ``P0133``."""
    a, b = two_bytes[0], two_bytes[1]
    return f"{_DTC_LETTER[a >> 6]}{(a >> 4) & 0x3}{a & 0xF:X}{b >> 4:X}{b & 0xF:X}"


def decode_mode03(response: bytes) -> list[str]:
    """Mode 03 stored DTCs. CAN responses carry a count byte after 0x43."""
    if not response or response[0] != MODE03_RESPONSE:
        raise ValueError("not a mode 03 positive response")
    count, body = response[1], response[2:]
    codes = [decode_dtc(body[i : i + 2]) for i in range(0, min(len(body), count * 2), 2)]
    return [c for c in codes if c != "P0000"]


def decode_vin(response: bytes) -> str:
    """Mode 09 PID 02: ``49 02 01`` + 17 ASCII characters."""
    if len(response) < 3 or response[0] != MODE09_RESPONSE or response[1] != 0x02:
        raise ValueError("not a mode 09 VIN response")
    vin = response[3:].decode("ascii", errors="strict").strip("\x00 ")
    if len(vin) != 17 or any(c in "IOQ" for c in vin):
        raise ValueError(f"invalid VIN {vin!r}")
    return vin


@dataclass(slots=True)
class IsoTpReassembler:
    """Receive side of ISO 15765-2 for one ECU response stream.

    Single frame (0x0N), first frame (0x1N NN), consecutive frames (0x2N). Flow
    control is sent by the polling device itself; this class only reassembles.
    """

    _expected: int = 0
    _buffer: bytearray = field(default_factory=bytearray)
    _next_seq: int = 1

    def feed(self, frame: bytes) -> bytes | None:
        kind = frame[0] >> 4
        if kind == 0x0:
            length = frame[0] & 0x0F
            return bytes(frame[1 : 1 + length])
        if kind == 0x1:
            self._expected = ((frame[0] & 0x0F) << 8) | frame[1]
            self._buffer = bytearray(frame[2:8])
            self._next_seq = 1
            return None
        if kind == 0x2:
            if not self._expected:
                return None
            if frame[0] & 0x0F != self._next_seq:
                self._expected = 0  # lost frame: drop the message, never guess
                return None
            self._buffer.extend(frame[1:8])
            self._next_seq = (self._next_seq + 1) & 0x0F
            if len(self._buffer) >= self._expected:
                message = bytes(self._buffer[: self._expected])
                self._expected = 0
                return message
        return None
