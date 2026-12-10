"""SAE J1939 decoding for passive, read-only CAN monitoring.

Covers the 29-bit identifier layout, the parameter groups the platform relies on
for engine hours, utilisation and health, DM1 active diagnostic trouble codes and
transport-protocol (TP.BAM / TP.CM_RTS observed passively) reassembly.

Scaling, offsets and byte positions follow the publicly documented J1939-71/-73
definitions. Signals use 1-based "byte.bit" positions in the standard; here they
are stored 0-based. Raw values in the "not available" or "error" ranges are never
converted into numbers: they come back as ``None`` with an explicit status so
that downstream logic can exclude them instead of storing a bogus 0 or 8031 rpm.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum

PGN_EEC1 = 61444  # Electronic Engine Controller 1 (0xF004)
PGN_HOURS = 65253  # Engine Hours, Revolutions (0xFEE5)
PGN_ET1 = 65262  # Engine Temperature 1 (0xFEEE)
PGN_LFE = 65266  # Fuel Economy (Liquid) (0xFEF2)
PGN_DD = 65276  # Dash Display (0xFEFC)
PGN_CCVS = 65265  # Cruise Control / Vehicle Speed (0xFEF1)
PGN_VDHR = 65217  # High Resolution Vehicle Distance (0xFEC1)
PGN_DM1 = 65226  # Active Diagnostic Trouble Codes (0xFECA)
PGN_TP_CM = 60416  # Transport Protocol - Connection Management (0xEC00)
PGN_TP_DT = 60160  # Transport Protocol - Data Transfer (0xEB00)

BROADCAST = 0xFF


class ValueStatus(StrEnum):
    VALID = "valid"
    NOT_AVAILABLE = "not_available"
    ERROR = "error"
    RESERVED = "reserved"


@dataclass(frozen=True, slots=True)
class CanId:
    """Decoded 29-bit J1939 identifier."""

    priority: int
    pgn: int
    source_address: int
    destination_address: int  # BROADCAST for PDU2 messages

    @classmethod
    def parse(cls, can_id: int) -> CanId:
        if not 0 <= can_id < (1 << 29):
            raise ValueError(f"not a 29-bit identifier: {can_id:#x}")
        priority = (can_id >> 26) & 0x7
        edp = (can_id >> 25) & 0x1
        dp = (can_id >> 24) & 0x1
        pf = (can_id >> 16) & 0xFF
        ps = (can_id >> 8) & 0xFF
        sa = can_id & 0xFF
        if pf < 240:  # PDU1: PS is a destination address, not part of the PGN
            pgn = (edp << 17) | (dp << 16) | (pf << 8)
            da = ps
        else:  # PDU2: PS is the group extension
            pgn = (edp << 17) | (dp << 16) | (pf << 8) | ps
            da = BROADCAST
        return cls(priority, pgn, sa, da)

    def build(self) -> int:
        """Inverse of :meth:`parse` (used by tests and simulators)."""
        pf = (self.pgn >> 8) & 0xFF
        ps = self.destination_address if pf < 240 else self.pgn & 0xFF
        return (
            (self.priority << 26)
            | (((self.pgn >> 16) & 0x3) << 24)
            | (pf << 16)
            | (ps << 8)
            | self.source_address
        )


@dataclass(frozen=True, slots=True)
class Spn:
    """A suspect parameter: where it sits in the 8-byte payload and how to scale it."""

    spn: int
    name: str
    start_byte: int  # 0-based
    start_bit: int  # 0-based bit inside start_byte (LSB = 0)
    length_bits: int
    resolution: float
    offset: float
    unit: str
    max_valid: float | None = None


@dataclass(frozen=True, slots=True)
class SignalValue:
    spn: int
    name: str
    value: float | None
    unit: str
    raw: int
    status: ValueStatus


# Parameter groups the platform consumes. Byte/bit positions converted to 0-based.
PGN_DEFINITIONS: dict[int, tuple[str, tuple[Spn, ...]]] = {
    PGN_EEC1: (
        "EEC1",
        (
            Spn(512, "drivers_demand_torque_pct", 1, 0, 8, 1, -125, "%"),
            Spn(513, "actual_engine_torque_pct", 2, 0, 8, 1, -125, "%"),
            Spn(190, "engine_speed", 3, 0, 16, 0.125, 0, "rpm", 8031.875),
        ),
    ),
    PGN_HOURS: (
        "HOURS",
        (
            Spn(247, "engine_total_hours", 0, 0, 32, 0.05, 0, "h", 210554060.75),
            Spn(249, "engine_total_revolutions", 4, 0, 32, 1000, 0, "r", 4211081215000),
        ),
    ),
    PGN_ET1: (
        "ET1",
        (
            Spn(110, "engine_coolant_temp", 0, 0, 8, 1, -40, "degC", 210),
            Spn(174, "engine_fuel_temp", 1, 0, 8, 1, -40, "degC", 210),
            Spn(175, "engine_oil_temp", 2, 0, 16, 0.03125, -273, "degC", 1734.96875),
        ),
    ),
    PGN_LFE: (
        "LFE",
        (
            Spn(183, "engine_fuel_rate", 0, 0, 16, 0.05, 0, "L/h", 3212.75),
            Spn(184, "instantaneous_fuel_economy", 2, 0, 16, 1 / 512, 0, "km/L", 125.5),
            Spn(51, "throttle_position_pct", 6, 0, 8, 0.4, 0, "%", 100),
        ),
    ),
    PGN_DD: (
        "DD",
        (
            Spn(80, "washer_fluid_level_pct", 0, 0, 8, 0.4, 0, "%", 100),
            Spn(96, "fuel_level_pct", 1, 0, 8, 0.4, 0, "%", 100),
            Spn(38, "fuel_level_2_pct", 6, 0, 8, 0.4, 0, "%", 100),
        ),
    ),
    PGN_CCVS: (
        "CCVS",
        (
            Spn(70, "parking_brake_switch", 0, 2, 2, 1, 0, "state"),
            Spn(84, "wheel_based_vehicle_speed", 1, 0, 16, 1 / 256, 0, "km/h", 250.996),
        ),
    ),
    PGN_VDHR: (
        "VDHR",
        (
            Spn(917, "total_vehicle_distance", 0, 0, 32, 0.005, 0, "km", 21055406.075),
            Spn(918, "trip_distance", 4, 0, 32, 0.005, 0, "km", 21055406.075),
        ),
    ),
}


def _extract_raw(data: bytes, spn: Spn) -> int:
    if spn.length_bits >= 8:
        nbytes = spn.length_bits // 8
        chunk = data[spn.start_byte : spn.start_byte + nbytes]
        if len(chunk) < nbytes:
            raise ValueError(f"payload too short for SPN {spn.spn}")
        return int.from_bytes(chunk, "little")  # J1939 is little-endian (Intel)
    if spn.start_byte >= len(data):
        raise ValueError(f"payload too short for SPN {spn.spn}")
    return (data[spn.start_byte] >> spn.start_bit) & ((1 << spn.length_bits) - 1)


def classify_raw(raw: int, length_bits: int) -> ValueStatus:
    """Map a raw value onto J1939-71 valid / error / not-available ranges."""
    if length_bits == 2:
        return {0b10: ValueStatus.ERROR, 0b11: ValueStatus.NOT_AVAILABLE}.get(
            raw, ValueStatus.VALID
        )
    if length_bits == 4:
        return {0xE: ValueStatus.ERROR, 0xF: ValueStatus.NOT_AVAILABLE}.get(raw, ValueStatus.VALID)
    if length_bits % 8:
        return ValueStatus.VALID
    top = raw >> (length_bits - 8)  # the most significant byte decides the range
    if top == 0xFF:
        return ValueStatus.NOT_AVAILABLE
    if top == 0xFE:
        return ValueStatus.ERROR
    if top > 0xFA:
        return ValueStatus.RESERVED
    return ValueStatus.VALID


def decode_signal(data: bytes, spn: Spn) -> SignalValue:
    raw = _extract_raw(data, spn)
    status = classify_raw(raw, spn.length_bits)
    value: float | None = None
    if status is ValueStatus.VALID:
        value = raw * spn.resolution + spn.offset
        if spn.max_valid is not None and value > spn.max_valid + 1e-9:
            status, value = ValueStatus.RESERVED, None
    return SignalValue(spn.spn, spn.name, value, spn.unit, raw, status)


@dataclass(frozen=True, slots=True)
class DecodedFrame:
    pgn: int
    acronym: str
    source_address: int
    signals: dict[str, SignalValue]

    def valid_values(self) -> dict[str, float]:
        """Only physically meaningful values; NA/error/reserved are dropped."""
        return {k: s.value for k, s in self.signals.items() if s.value is not None}


def decode_pgn(pgn: int, data: bytes, source_address: int = 0) -> DecodedFrame:
    if pgn not in PGN_DEFINITIONS:
        raise KeyError(f"PGN {pgn} is not in the decoder catalogue")
    acronym, spns = PGN_DEFINITIONS[pgn]
    signals = {s.name: decode_signal(data, s) for s in spns}
    return DecodedFrame(pgn, acronym, source_address, signals)


# ---------------------------------------------------------------- DM1 faults


class LampStatus(StrEnum):
    OFF = "off"
    ON = "on"
    ERROR = "error"
    NOT_AVAILABLE = "not_available"


_LAMP = (LampStatus.OFF, LampStatus.ON, LampStatus.ERROR, LampStatus.NOT_AVAILABLE)


@dataclass(frozen=True, slots=True)
class Dtc:
    spn: int
    fmi: int
    occurrence_count: int | None
    conversion_method: int


@dataclass(frozen=True, slots=True)
class Dm1:
    source_address: int
    malfunction_indicator: LampStatus
    red_stop: LampStatus
    amber_warning: LampStatus
    protect: LampStatus
    dtcs: tuple[Dtc, ...]

    @property
    def any_lamp_on(self) -> bool:
        lamps = (self.malfunction_indicator, self.red_stop, self.amber_warning, self.protect)
        return any(lamp is LampStatus.ON for lamp in lamps)


FMI_DESCRIPTIONS = {
    0: "data valid but above normal operating range (most severe)",
    1: "data valid but below normal operating range (most severe)",
    2: "data erratic, intermittent or incorrect",
    3: "voltage above normal or shorted to high source",
    4: "voltage below normal or shorted to low source",
    5: "current below normal or open circuit",
    6: "current above normal or grounded circuit",
    7: "mechanical system not responding or out of adjustment",
    8: "abnormal frequency, pulse width or period",
    9: "abnormal update rate",
    10: "abnormal rate of change",
    11: "root cause not known",
    12: "bad intelligent device or component",
    13: "out of calibration",
    14: "special instructions",
    15: "data valid but above normal operating range (least severe)",
    16: "data valid but above normal operating range (moderately severe)",
    17: "data valid but below normal operating range (least severe)",
    18: "data valid but below normal operating range (moderately severe)",
    19: "received network data in error",
    31: "condition exists",
}


def decode_dm1(data: bytes, source_address: int = 0) -> Dm1:
    """Decode DM1 (single frame or TP-reassembled payload).

    Byte 1 carries four 2-bit lamp states; each DTC is 4 bytes: SPN (19 bits split
    over bytes 3, 4 and the top 3 bits of byte 5), FMI (low 5 bits of byte 5),
    conversion method (bit 8 of byte 6) and occurrence count (low 7 bits of byte 6).
    An all-zero DTC (SPN 0 / FMI 0) is the standard "no active faults" filler and
    0xFF padding is ignored.
    """
    if len(data) < 6:
        raise ValueError("DM1 payload must be at least 6 bytes")
    lamps = data[0]
    dtcs: list[Dtc] = []
    for i in range(2, len(data) - 3, 4):
        b = data[i : i + 4]
        if b == b"\xff\xff\xff\xff":
            continue
        spn = b[0] | (b[1] << 8) | ((b[2] >> 5) << 16)
        fmi = b[2] & 0x1F
        cm = (b[3] >> 7) & 0x1
        oc = b[3] & 0x7F
        if spn == 0 and fmi == 0:
            continue
        dtcs.append(Dtc(spn, fmi, None if oc == 0x7F else oc, cm))
    return Dm1(
        source_address,
        malfunction_indicator=_LAMP[(lamps >> 6) & 0x3],
        red_stop=_LAMP[(lamps >> 4) & 0x3],
        amber_warning=_LAMP[(lamps >> 2) & 0x3],
        protect=_LAMP[lamps & 0x3],
        dtcs=tuple(dtcs),
    )


# ------------------------------------------------------- transport protocol

TP_CM_RTS = 16
TP_CM_BAM = 32
TP_CM_ABORT = 255


@dataclass(slots=True)
class _Session:
    pgn: int
    size: int
    packets: int
    received: dict[int, bytes] = field(default_factory=dict)


@dataclass(slots=True)
class TransportReassembler:
    """Passive J1939-21 transport-protocol listener.

    Reassembles BAM broadcasts and *observed* RTS/CTS transfers without ever
    transmitting (no CTS, no ACK): the monitor must stay read-only on the bus.
    Sessions are keyed by (source, destination) as the standard allows one
    concurrent session per pair.
    """

    sessions: dict[tuple[int, int], _Session] = field(default_factory=dict)

    def feed(self, can_id: int, data: bytes) -> tuple[int, int, bytes] | None:
        """Feed one frame; returns (pgn, source, payload) when a message completes."""
        cid = CanId.parse(can_id)
        key = (cid.source_address, cid.destination_address)
        if cid.pgn == PGN_TP_CM:
            control = data[0]
            if control in (TP_CM_BAM, TP_CM_RTS):
                size = data[1] | (data[2] << 8)
                packets = data[3]
                pgn = data[5] | (data[6] << 8) | (data[7] << 16)
                if not 9 <= size <= 1785 or packets != -(-size // 7):
                    self.sessions.pop(key, None)
                    return None
                self.sessions[key] = _Session(pgn, size, packets)
            elif control == TP_CM_ABORT:
                self.sessions.pop(key, None)
            return None
        if cid.pgn == PGN_TP_DT:
            session = self.sessions.get(key)
            if session is None:
                return None
            seq = data[0]
            if not 1 <= seq <= session.packets:
                self.sessions.pop(key, None)
                return None
            session.received[seq] = bytes(data[1:8])
            if len(session.received) == session.packets:
                payload = b"".join(session.received[i] for i in range(1, session.packets + 1))
                del self.sessions[key]
                return session.pgn, cid.source_address, payload[: session.size]
        return None
