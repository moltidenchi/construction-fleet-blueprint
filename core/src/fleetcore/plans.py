"""Alternative-plan engine: rank actionable options when an incident threatens a task.

Phase 2 uses transparent rules and weighted scoring (Phase 3 swaps the
hand-set inputs, e.g. repair duration, for predictions). Each option is costed
the same way so they compare like-for-like:

* ``delay_h``          hours until the task can resume
* ``direct_cost``      rental / operating cost for the remaining work + transport
* ``idle_crew_cost``   ``delay_h`` x crew cost per hour
* ``penalty_exposure`` liquidated damages for the delay beyond the schedule float

Hard constraints (wrong class, too small, unavailable, service due during the
job, no truck-compatible route) exclude an option with a stated reason instead
of hiding it, so dispatchers see why the "obvious" machine was not proposed.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from enum import StrEnum


class OptionKind(StrEnum):
    OWNED_SUBSTITUTE = "owned_substitute"
    RENTAL = "rental"
    REPAIR_AND_WAIT = "repair_and_wait"
    RESCHEDULE = "reschedule"


@dataclass(frozen=True, slots=True)
class Incident:
    task_id: str
    required_class: str
    min_capacity: float  # e.g. operating weight in tonnes
    site_lat: float
    site_lon: float
    remaining_task_h: float
    crew_cost_per_h: float
    penalty_per_day: float
    schedule_float_h: float  # slack before liquidated damages start
    compatible_classes: frozenset[str] = frozenset()


@dataclass(frozen=True, slots=True)
class Option:
    option_id: str
    kind: OptionKind
    label: str
    asset_class: str | None = None
    capacity: float | None = None
    lat: float | None = None
    lon: float | None = None
    available: bool = True
    hourly_cost: float = 0.0
    daily_rate: float = 0.0
    transport_cost: float = 0.0
    lead_time_h: float = 0.0  # loading / vendor dispatch / repair duration
    hours_to_service: float | None = None
    truck_route_ok: bool = True
    reliability: float = 0.9  # 0..1: vendor on-time rate, repair estimate confidence
    note: str = ""


@dataclass(frozen=True, slots=True)
class Weights:
    cost: float = 0.45
    delay: float = 0.35
    risk: float = 0.20

    def normalised(self) -> Weights:
        total = self.cost + self.delay + self.risk
        if total <= 0:
            raise ValueError("weights must sum to a positive number")
        return Weights(self.cost / total, self.delay / total, self.risk / total)


@dataclass(frozen=True, slots=True)
class RankedOption:
    option: Option
    feasible: bool
    reasons: tuple[str, ...]
    distance_km: float | None
    delay_h: float
    direct_cost: float
    idle_crew_cost: float
    penalty_exposure: float
    score: float = 0.0
    rank: int | None = None

    @property
    def total_cost(self) -> float:
        return self.direct_cost + self.idle_crew_cost + self.penalty_exposure


@dataclass(frozen=True, slots=True)
class PlanSettings:
    road_factor: float = 1.3  # crow-flies to road distance
    lowbed_speed_kmh: float = 45.0
    workday_h: float = 8.0
    weights: Weights = field(default_factory=Weights)


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0088
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def _cost_option(inc: Incident, o: Option, s: PlanSettings) -> RankedOption:
    reasons: list[str] = []
    distance = None
    travel_h = 0.0
    if o.lat is not None and o.lon is not None:
        distance = haversine_km(inc.site_lat, inc.site_lon, o.lat, o.lon) * s.road_factor
        travel_h = distance / s.lowbed_speed_kmh
    delay_h = o.lead_time_h + travel_h
    if o.kind in (OptionKind.OWNED_SUBSTITUTE, OptionKind.RENTAL):
        allowed = {inc.required_class} | set(inc.compatible_classes)
        if o.asset_class not in allowed:
            reasons.append(f"class {o.asset_class} cannot do {inc.required_class} work")
        if o.capacity is not None and o.capacity < inc.min_capacity:
            reasons.append(f"capacity {o.capacity} below required {inc.min_capacity}")
        if not o.available:
            reasons.append("not available in the window")
        if o.hours_to_service is not None and o.hours_to_service < inc.remaining_task_h:
            reasons.append(
                f"service due in {o.hours_to_service:.0f} h, job needs {inc.remaining_task_h:.0f} h"
            )
        if not o.truck_route_ok:
            reasons.append("no truck-compatible route (weight/height restriction)")
    if o.kind is OptionKind.RENTAL:
        days = math.ceil(inc.remaining_task_h / s.workday_h)
        direct = days * o.daily_rate + o.transport_cost
    else:
        direct = inc.remaining_task_h * o.hourly_cost + o.transport_cost
    idle_crew = delay_h * inc.crew_cost_per_h
    late_h = max(0.0, delay_h - inc.schedule_float_h)
    penalty = late_h / 24 * inc.penalty_per_day
    return RankedOption(
        o,
        not reasons,
        tuple(reasons),
        distance,
        round(delay_h, 2),
        round(direct, 2),
        round(idle_crew, 2),
        round(penalty, 2),
    )


def _minmax(values: list[float]) -> list[float]:
    lo, hi = min(values), max(values)
    return [0.0 if hi == lo else (v - lo) / (hi - lo) for v in values]


def rank_options(
    incident: Incident, options: list[Option], settings: PlanSettings | None = None
) -> list[RankedOption]:
    """Score feasible options (1.0 = best on every criterion); infeasible ones follow, unranked."""
    s = settings or PlanSettings()
    w = s.weights.normalised()
    costed = [_cost_option(incident, o, s) for o in options]
    feasible = [c for c in costed if c.feasible]
    ranked: list[RankedOption] = []
    if feasible:
        cost_n = _minmax([c.total_cost for c in feasible])
        delay_n = _minmax([c.delay_h for c in feasible])
        risk = [1 - c.option.reliability for c in feasible]
        scored = []
        for c, cn, dn, rk in zip(feasible, cost_n, delay_n, risk, strict=True):
            score = 1 - (w.cost * cn + w.delay * dn + w.risk * rk)
            scored.append((round(score, 4), c))
        scored.sort(key=lambda t: (-t[0], t[1].total_cost, t[1].option.option_id))
        for i, (score, c) in enumerate(scored, start=1):
            ranked.append(_with(c, score, i))
    ranked.extend(_with(c, 0.0, None) for c in costed if not c.feasible)
    return ranked


def _with(c: RankedOption, score: float, rank: int | None) -> RankedOption:
    return RankedOption(
        c.option,
        c.feasible,
        c.reasons,
        c.distance_km,
        c.delay_h,
        c.direct_cost,
        c.idle_crew_cost,
        c.penalty_exposure,
        score,
        rank,
    )
