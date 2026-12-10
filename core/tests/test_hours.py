from datetime import timedelta

import pytest
from hypothesis import given
from hypothesis import strategies as st

from fleetcore.hours import EngineState, HoursRules, Sample, classify, classify_sample

from .conftest import T0, at


def series(spec: list[tuple[int, dict]], step_s: int = 30) -> list[Sample]:
    """spec: list of (number_of_samples, sample_kwargs)."""
    out, i = [], 0
    for n, kw in spec:
        for _ in range(n):
            out.append(Sample(ts=T0 + timedelta(seconds=i * step_s), **kw))
            i += 1
    return out


WORK = {"ignition": True, "rpm": 1800, "load_pct": 70}
IDLE = {"ignition": True, "rpm": 750, "load_pct": 10}
OFF = {"ignition": False, "rpm": 0}


def test_basic_split():
    # 60 min work, 30 min idle, 30 min off (+1 closing sample)
    s = series([(120, WORK), (60, IDLE), (60, OFF), (1, OFF)])
    out = classify(s)
    assert out.productive_h == pytest.approx(1.0, abs=1e-3)
    assert out.idle_h == pytest.approx(0.5, abs=1e-3)
    assert out.off_h == pytest.approx(0.5, abs=1e-3)
    assert out.engine_h == pytest.approx(1.5, abs=1e-3)
    assert out.idle_ratio == pytest.approx(1 / 3, abs=1e-3)


def test_short_blip_is_debounced():
    s = series([(20, WORK), (1, IDLE), (20, WORK), (1, OFF)])  # 30 s idle blip
    out = classify(s)
    assert out.idle_h == 0
    assert [iv.state for iv in out.intervals] == [EngineState.PRODUCTIVE]


def test_off_boundary_is_not_debounced():
    s = series([(20, WORK), (1, OFF), (20, WORK), (1, OFF)])
    states = [iv.state for iv in classify(s).intervals]
    assert states == [EngineState.PRODUCTIVE, EngineState.OFF, EngineState.PRODUCTIVE]


def test_gap_becomes_unknown_not_productive():
    s = [
        Sample(at(0), **WORK),
        Sample(at(1), **WORK),
        Sample(at(61), **WORK),  # 60 min silence
        Sample(at(62), **OFF),
    ]
    out = classify(s)
    assert out.unknown_h == pytest.approx(1.0, abs=1e-3)
    assert out.productive_h == pytest.approx(2 / 60, abs=1e-3)


def test_invalid_samples_are_excluded():
    s = [Sample(at(0), **WORK), Sample(at(5), valid=False, **WORK), Sample(at(10), **OFF)]
    out = classify(s, HoursRules(min_state_s=0))
    assert out.excluded_samples == 1
    assert out.unknown_h == pytest.approx(5 / 60, abs=1e-3)
    assert out.productive_h == pytest.approx(5 / 60, abs=1e-3)


def test_key_on_engine_off_is_not_engine_hours():
    assert classify_sample(Sample(at(), ignition=True, rpm=0), HoursRules()) is EngineState.OFF


def test_travel_rule_is_configurable():
    s = Sample(at(), ignition=True, rpm=1200, load_pct=5, speed_kmh=8)
    assert classify_sample(s, HoursRules()) is EngineState.PRODUCTIVE
    assert classify_sample(s, HoursRules(travel_counts_as_productive=False)) is EngineState.IDLE


def test_rpm_trigger_for_assets_without_load_signal():
    s = Sample(at(), ignition=True, rpm=1600)
    assert classify_sample(s, HoursRules()) is EngineState.IDLE
    assert classify_sample(s, HoursRules(productive_rpm_min=1400)) is EngineState.PRODUCTIVE


def test_unsorted_input_and_duplicate_timestamps():
    s = series([(10, WORK), (1, OFF)])
    shuffled = [*list(reversed(s)), s[3]]
    assert classify(shuffled).productive_h == classify(s).productive_h


def test_empty_and_single():
    assert classify([]).engine_h == 0
    assert classify([Sample(at(), **WORK)]).engine_h == 0


@given(st.lists(st.sampled_from([WORK, IDLE, OFF]), min_size=2, max_size=200))
def test_totals_match_wall_clock(kinds):
    s = [Sample(T0 + timedelta(seconds=30 * i), **k) for i, k in enumerate(kinds)]
    out = classify(s)
    total = out.productive_h + out.idle_h + out.off_h + out.unknown_h
    assert total == pytest.approx((len(s) - 1) * 30 / 3600, abs=1e-3)
