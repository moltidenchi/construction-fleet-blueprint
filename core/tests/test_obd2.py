import pytest

from fleetcore import obd2
from fleetcore.obd2 import MonitorStatus, Reading


def r(text: str):
    return obd2.decode_mode01(obd2.parse_hex(text))


@pytest.mark.parametrize(
    ("resp", "name", "value"),
    [
        ("41 0C 1A F8", "engine_speed", 1726.0),
        ("41 05 7B", "coolant_temp", 83),
        ("41 04 80", "engine_load_pct", 50.196),
        ("41 0D 3C", "vehicle_speed", 60),
        ("41 2F FF", "fuel_level_pct", 100.0),
        ("41 42 34 BC", "control_module_voltage", 13.5),
        ("41 5E 01 F4", "engine_fuel_rate", 25.0),
        ("41 1F 0E 10", "run_time_since_start", 3600),
        ("41 A6 00 01 E2 40", "odometer", 12345.6),
    ],
)
def test_mode01_formulas(resp, name, value):
    out = r(resp)
    assert isinstance(out, Reading)
    assert out.name == name
    assert out.value == pytest.approx(value)


def test_supported_pids_bitmap():
    pids = r("41 00 BE 1F A8 13")
    assert pids == frozenset(
        {
            0x01,
            0x03,
            0x04,
            0x05,
            0x06,
            0x07,
            0x0C,
            0x0D,
            0x0E,
            0x0F,
            0x10,
            0x11,
            0x13,
            0x15,
            0x1C,
            0x1F,
            0x20,
        }
    )


def test_discover_excludes_block_flags():
    found = obd2.discover_pids(
        [obd2.parse_hex("41 00 BE 1F A8 13"), obd2.parse_hex("41 20 80 00 00 01")]
    )
    assert 0x21 in found
    assert 0x20 not in found
    assert 0x40 not in found


def test_discover_rejects_non_bitmap():
    with pytest.raises(ValueError, match="supported-PID"):
        obd2.discover_pids([obd2.parse_hex("41 0C 1A F8")])


def test_monitor_status():
    assert r("41 01 83 07 65 04") == MonitorStatus(mil_on=True, dtc_count=3)


def test_rejects_wrong_mode_and_short_data():
    with pytest.raises(ValueError, match="mode 01"):
        r("7F 01 12")
    with pytest.raises(ValueError, match="2 data bytes"):
        r("41 0C 1A")
    with pytest.raises(KeyError):
        r("41 99 00")


def test_mode03_dtcs():
    assert obd2.decode_mode03(obd2.parse_hex("43 02 01 33 02 01")) == ["P0133", "P0201"]
    assert obd2.decode_mode03(obd2.parse_hex("43 01 C1 23")) == ["U0123"]
    assert obd2.decode_mode03(obd2.parse_hex("43 00")) == []


def test_isotp_vin():
    tp = obd2.IsoTpReassembler()
    assert tp.feed(obd2.parse_hex("10 14 49 02 01 31 4D 38")) is None
    assert tp.feed(obd2.parse_hex("21 47 44 4D 39 41 58 4B")) is None
    msg = tp.feed(obd2.parse_hex("22 50 30 34 32 37 38 38"))
    assert msg is not None
    assert obd2.decode_vin(msg) == "1M8GDM9AXKP042788"


def test_isotp_single_frame():
    assert obd2.IsoTpReassembler().feed(obd2.parse_hex("04 41 0C 1A F8 00 00 00")) == bytes(
        [0x41, 0x0C, 0x1A, 0xF8]
    )


def test_isotp_lost_frame_drops_message():
    tp = obd2.IsoTpReassembler()
    tp.feed(obd2.parse_hex("10 14 49 02 01 31 4D 38"))
    assert tp.feed(obd2.parse_hex("22 50 30 34 32 37 38 38")) is None
    assert tp.feed(obd2.parse_hex("21 47 44 4D 39 41 58 4B")) is None


def test_invalid_vin():
    with pytest.raises(ValueError, match="invalid VIN"):
        obd2.decode_vin(b"\x49\x02\x01" + b"IOQ45678901234567")


def test_blueprint_board_examples() -> None:
    rpm = obd2.decode_mode01(bytes.fromhex("410C1AF8"))
    coolant = obd2.decode_mode01(bytes.fromhex("41057B"))
    assert isinstance(rpm, Reading)
    assert isinstance(coolant, Reading)
    assert (rpm.value, rpm.unit) == (1726.0, "rpm")
    assert (coolant.value, coolant.unit) == (83, "degC")
