"""Productive / idle hours classification from telemetry samples.

Rules are data, not code, so each tenant (or asset class) can tune them: an
excavator is productive when hydraulic load is up, a generator when it carries
electrical load, a truck when it moves. Samples carry quality flags; invalid
samples and gaps longer than ``max_gap_s`` are never silently attributed to a
state, they are reported as ``unknown`` so billing can treat them explicitly.
"""

from __future__ import annotations

import itertools
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum


class EngineState(StrEnum):
    OFF = "off"
    IDLE = "idle"
    PRODUCTIVE = "productive"
    UNKNOWN = "unknown"


@dataclass(frozen=True, slots=True)
class Sample:
    ts: datetime
    ignition: bool | None
    rpm: float | None = None
    load_pct: float | None = None
    speed_kmh: float | None = None
    valid: bool = True  # quality flag from ingestion (range/plausibility checks)


@dataclass(frozen=True, slots=True)
class HoursRules:
    """Configurable classification rules (per tenant / asset class)."""

    running_rpm_min: float = 400.0  # below this with ignition on = cranking/stalled
    productive_load_pct_min: float = 30.0
    productive_rpm_min: float | None = None  # optional alternative trigger
    travel_counts_as_productive: bool = True
    travel_speed_kmh_min: float = 3.0
    max_gap_s: float = 300.0
    min_state_s: float = 60.0  # debounce: shorter blips merge into the neighbour


@dataclass(frozen=True, slots=True)
class Interval:
    state: EngineState
    start: datetime
    end: datetime

    @property
    def seconds(self) -> float:
        return (self.end - self.start).total_seconds()


@dataclass(frozen=True, slots=True)
class HoursSummary:
    intervals: tuple[Interval, ...]
    productive_h: float
    idle_h: float
    off_h: float
    unknown_h: float
    excluded_samples: int

    @property
    def engine_h(self) -> float:
        return self.productive_h + self.idle_h

    @property
    def idle_ratio(self) -> float:
        return self.idle_h / self.engine_h if self.engine_h else 0.0


def classify_sample(s: Sample, rules: HoursRules) -> EngineState:
    if not s.valid or s.ignition is None:
        return EngineState.UNKNOWN
    if not s.ignition:
        return EngineState.OFF
    if s.rpm is not None and s.rpm < rules.running_rpm_min:
        return EngineState.OFF  # key on, engine not running: not engine hours
    if s.load_pct is not None and s.load_pct >= rules.productive_load_pct_min:
        return EngineState.PRODUCTIVE
    if (
        rules.productive_rpm_min is not None
        and s.rpm is not None
        and s.rpm >= rules.productive_rpm_min
    ):
        return EngineState.PRODUCTIVE
    if (
        rules.travel_counts_as_productive
        and s.speed_kmh is not None
        and s.speed_kmh >= rules.travel_speed_kmh_min
    ):
        return EngineState.PRODUCTIVE
    return EngineState.IDLE


def _merge_adjacent(intervals: list[Interval]) -> list[Interval]:
    merged: list[Interval] = []
    for iv in intervals:
        if merged and merged[-1].state is iv.state and merged[-1].end == iv.start:
            merged[-1] = Interval(iv.state, merged[-1].start, iv.end)
        else:
            merged.append(iv)
    return merged


def _debounce(intervals: list[Interval], min_s: float) -> list[Interval]:
    """Fold short IDLE/PRODUCTIVE blips into the preceding running state.

    Only flips between the two running states are debounced; OFF and UNKNOWN
    boundaries are facts and are never moved.
    """
    running = {EngineState.IDLE, EngineState.PRODUCTIVE}
    out: list[Interval] = []
    for iv in intervals:
        prev = out[-1] if out else None
        if (
            prev is not None
            and iv.state in running
            and prev.state in running
            and prev.end == iv.start
            and iv.seconds < min_s
        ):
            out[-1] = Interval(prev.state, prev.start, iv.end)
        else:
            out.append(iv)
    return _merge_adjacent(out)


def classify(samples: list[Sample], rules: HoursRules | None = None) -> HoursSummary:
    """Turn an ordered sample stream into state intervals and hour totals.

    Each sample's state holds until the next sample (sample-and-hold), unless the
    gap exceeds ``max_gap_s``; then the gap is ``unknown``.
    """
    rules = rules or HoursRules()
    ordered = sorted(samples, key=lambda s: s.ts)
    excluded = sum(1 for s in ordered if not s.valid)
    raw: list[Interval] = []
    for cur, nxt in itertools.pairwise(ordered):
        if nxt.ts == cur.ts:
            continue
        gap = (nxt.ts - cur.ts).total_seconds()
        state = classify_sample(cur, rules) if gap <= rules.max_gap_s else EngineState.UNKNOWN
        raw.append(Interval(state, cur.ts, nxt.ts))
    intervals = _debounce(_merge_adjacent(raw), rules.min_state_s)
    totals = dict.fromkeys(EngineState, 0.0)
    for iv in intervals:
        totals[iv.state] += iv.seconds / 3600
    return HoursSummary(
        tuple(intervals),
        productive_h=round(totals[EngineState.PRODUCTIVE], 4),
        idle_h=round(totals[EngineState.IDLE], 4),
        off_h=round(totals[EngineState.OFF], 4),
        unknown_h=round(totals[EngineState.UNKNOWN], 4),
        excluded_samples=excluded,
    )
