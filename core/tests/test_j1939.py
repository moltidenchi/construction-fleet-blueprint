import pytest
from hypothesis import given
from hypothesis import strategies as st

from fleetcore import j1939
from fleetcore.j1939 import CanId, LampStatus, ValueStatus


def b(hexstr: str) -> bytes:
    return bytes.fromhex(hexstr.replace(" ", ""))


class TestCanId:
    def test_pdu2_broadcast(self):
        cid = CanId.parse(0x0CF00400)
        assert (cid.priority, cid.pgn, cid.source_address) == (3, 61444, 0x00)
        assert cid.destination_address == j1939.BROADCAST

    def test_pdu1_destination_is_not_part_of_pgn(self):
        cid = CanId.parse(0x18EA0017)  # request PGN 59904 sent to DA 0x00 from 0x17
        assert cid.pgn == 59904
        assert cid.destination_address == 0x00
        assert cid.source_address == 0x17

    def test_rejects_11_bit_overflow(self):
        with pytest.raises(ValueError, match="29-bit"):
            CanId.parse(1 << 29)

    @given(
        st.integers(0, 7),
        st.sampled_from([61444, 65253, 65226, 59904, 60416, 60160]),
        st.integers(0, 255),
        st.integers(0, 255),
    )
    def test_roundtrip(self, prio, pgn, sa, da):
        pf = (pgn >> 8) & 0xFF
        cid = CanId(prio, pgn, sa, da if pf < 240 else j1939.BROADCAST)
        assert CanId.parse(cid.build()) == cid


class TestRanges:
    @pytest.mark.parametrize(
        ("raw", "bits", "status"),
        [
            (0xFA, 8, ValueStatus.VALID),
            (0xFB, 8, ValueStatus.RESERVED),
            (0xFE, 8, ValueStatus.ERROR),
            (0xFF, 8, ValueStatus.NOT_AVAILABLE),
            (0xFAFF, 16, ValueStatus.VALID),
            (0xFE12, 16, ValueStatus.ERROR),
            (0xFFFF, 16, ValueStatus.NOT_AVAILABLE),
            (0xFAFFFFFF, 32, ValueStatus.VALID),
            (0xFE000000, 32, ValueStatus.ERROR),
            (0xFFFFFFFF, 32, ValueStatus.NOT_AVAILABLE),
            (0b10, 2, ValueStatus.ERROR),
            (0b11, 2, ValueStatus.NOT_AVAILABLE),
            (0b01, 2, ValueStatus.VALID),
        ],
    )
    def test_classify_raw(self, raw, bits, status):
        assert j1939.classify_raw(raw, bits) is status


class TestPgns:
    def test_eec1_engine_speed_and_torque(self):
        f = j1939.decode_pgn(61444, b("F0 7D AF E0 2E 00 F0 FF"))
        assert f.signals["engine_speed"].value == 1500.0
        assert f.signals["actual_engine_torque_pct"].value == 50
        assert f.signals["drivers_demand_torque_pct"].value == 0

    def test_eec1_not_available_speed_is_none_not_8031(self):
        f = j1939.decode_pgn(61444, b("FF FF FF FF FF FF FF FF"))
        sig = f.signals["engine_speed"]
        assert sig.value is None
        assert sig.status is ValueStatus.NOT_AVAILABLE
        assert f.valid_values() == {}

    def test_engine_hours(self):
        f = j1939.decode_pgn(65253, b("72 60 00 00 FF FF FF FF"))
        assert f.signals["engine_total_hours"].value == pytest.approx(1234.5)
        assert f.signals["engine_total_revolutions"].status is ValueStatus.NOT_AVAILABLE

    def test_engine_temperature(self):
        f = j1939.decode_pgn(65262, b("82 FF 00 2E FF FF FF FF"))
        assert f.signals["engine_coolant_temp"].value == 90
        assert f.signals["engine_fuel_temp"].value is None
        assert f.signals["engine_oil_temp"].value == pytest.approx(95.0)

    def test_fuel_rate_and_error_economy(self):
        f = j1939.decode_pgn(65266, b("FA 00 00 FE FF FF 64 FF"))
        assert f.signals["engine_fuel_rate"].value == pytest.approx(12.5)
        assert f.signals["instantaneous_fuel_economy"].status is ValueStatus.ERROR
        assert f.signals["throttle_position_pct"].value == pytest.approx(40.0)

    def test_fuel_level(self):
        f = j1939.decode_pgn(65276, b("FF 9C FF FF FF FF FF FF"))
        assert f.signals["fuel_level_pct"].value == pytest.approx(62.4)
        assert f.signals["washer_fluid_level_pct"].value is None

    def test_fuel_level_reserved_above_100(self):
        f = j1939.decode_pgn(65276, b("FF FB FF FF FF FF FF FF"))
        assert f.signals["fuel_level_pct"].status is ValueStatus.RESERVED

    def test_wheel_speed_and_parking_brake_bits(self):
        f = j1939.decode_pgn(65265, b("F7 80 0C FF FF FF FF FF"))
        assert f.signals["wheel_based_vehicle_speed"].value == pytest.approx(12.5)
        assert f.signals["parking_brake_switch"].value == 1

    def test_high_resolution_distance(self):
        f = j1939.decode_pgn(65217, b("9D C2 78 01 FF FF FF FF"))
        assert f.signals["total_vehicle_distance"].value == pytest.approx(123456.785)
        assert f.signals["trip_distance"].value is None

    def test_max_valid_distance_is_valid(self):
        f = j1939.decode_pgn(65217, b("FF FF FF FA 00 00 00 00"))
        assert f.signals["total_vehicle_distance"].status is ValueStatus.VALID

    def test_short_payload_raises(self):
        with pytest.raises(ValueError, match="too short"):
            j1939.decode_pgn(65253, b("72 60"))

    def test_unknown_pgn(self):
        with pytest.raises(KeyError):
            j1939.decode_pgn(12345, bytes(8))


class TestDm1:
    def test_single_dtc_and_lamps(self):
        dm1 = j1939.decode_dm1(b("14 FF 6E 00 00 03 FF FF"), source_address=0)
        assert dm1.red_stop is LampStatus.ON
        assert dm1.amber_warning is LampStatus.ON
        assert dm1.malfunction_indicator is LampStatus.OFF
        assert dm1.any_lamp_on
        assert len(dm1.dtcs) == 1
        assert (dm1.dtcs[0].spn, dm1.dtcs[0].fmi, dm1.dtcs[0].occurrence_count) == (110, 0, 3)

    def test_no_active_faults_filler(self):
        dm1 = j1939.decode_dm1(b("00 FF 00 00 00 00 FF FF"))
        assert dm1.dtcs == ()
        assert not dm1.any_lamp_on

    def test_19_bit_spn_and_unknown_occurrence(self):
        dm1 = j1939.decode_dm1(b("04 FF 00 F0 FF 7F"))
        assert dm1.dtcs[0].spn == 0x7F000
        assert dm1.dtcs[0].fmi == 31
        assert dm1.dtcs[0].occurrence_count is None

    def test_too_short(self):
        with pytest.raises(ValueError, match="6 bytes"):
            j1939.decode_dm1(b("00 FF"))


class TestTransport:
    CM = 0x1CECFF00
    DT = 0x1CEBFF00

    def test_bam_multi_dtc_dm1(self):
        tp = j1939.TransportReassembler()
        assert tp.feed(self.CM, b("20 0A 00 02 FF CA FE 00")) is None
        assert tp.feed(self.DT, b("01 14 FF 6E 00 00 03 00")) is None
        done = tp.feed(self.DT, b("02 F0 FF 01 FF FF FF FF"))
        assert done is not None
        pgn, sa, payload = done
        assert (pgn, sa, len(payload)) == (65226, 0, 10)
        dm1 = j1939.decode_dm1(payload)
        assert [d.spn for d in dm1.dtcs] == [110, 0x7F000]

    def test_out_of_order_packets_still_complete(self):
        tp = j1939.TransportReassembler()
        tp.feed(self.CM, b("20 0A 00 02 FF CA FE 00"))
        assert tp.feed(self.DT, b("02 F0 FF 01 FF FF FF FF")) is None
        assert tp.feed(self.DT, b("01 14 FF 6E 00 00 03 00")) is not None

    def test_inconsistent_announcement_is_ignored(self):
        tp = j1939.TransportReassembler()
        tp.feed(self.CM, b("20 0A 00 05 FF CA FE 00"))  # 10 bytes cannot need 5 packets
        assert tp.feed(self.DT, b("01 14 FF 6E 00 00 03 00")) is None

    def test_abort_discards_session(self):
        tp = j1939.TransportReassembler()
        tp.feed(self.CM, b("20 0A 00 02 FF CA FE 00"))
        tp.feed(self.CM, b("FF FF FF FF FF CA FE 00"))
        assert tp.feed(self.DT, b("01 14 FF 6E 00 00 03 00")) is None

    def test_bad_sequence_number_drops_session(self):
        tp = j1939.TransportReassembler()
        tp.feed(self.CM, b("20 0A 00 02 FF CA FE 00"))
        assert tp.feed(self.DT, b("09 00 00 00 00 00 00 00")) is None
        assert tp.sessions == {}

    def test_dt_without_session(self):
        assert j1939.TransportReassembler().feed(self.DT, b("01 00 00 00 00 00 00 00")) is None


def test_blueprint_board_examples() -> None:
    """The decodes printed on the device-integration board (docs) stay true."""
    eec1 = CanId.parse(0x0CF00400)
    assert (eec1.pgn, eec1.source_address) == (61444, 0)
    frame = j1939.decode_pgn(eec1.pgn, bytes.fromhex("F07D7D603BFFFFFF"))
    assert frame.signals["engine_speed"].value == 1900.0

    et1 = j1939.decode_pgn(CanId.parse(0x18FEEE00).pgn, bytes.fromhex("94FFFFFFFFFFFFFF"))
    assert et1.signals["engine_coolant_temp"].value == 108
    assert et1.signals["engine_fuel_temp"].status is ValueStatus.NOT_AVAILABLE
    assert et1.signals["engine_oil_temp"].value is None

    hours = j1939.decode_pgn(CanId.parse(0x18FEE500).pgn, bytes.fromhex("2C1D0400FFFFFFFF"))
    assert hours.signals["engine_total_hours"].value == pytest.approx(13480.6)
    assert hours.signals["engine_total_revolutions"].status is ValueStatus.NOT_AVAILABLE

    assert CanId.parse(0x18FECA00).pgn == 65226
    dm1 = j1939.decode_dm1(bytes.fromhex("10FF6E000003FFFF"))
    assert dm1.red_stop is LampStatus.ON
    assert dm1.malfunction_indicator is LampStatus.OFF
    assert [(d.spn, d.fmi, d.occurrence_count) for d in dm1.dtcs] == [(110, 0, 3)]
