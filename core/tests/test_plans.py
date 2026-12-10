import dataclasses

import pytest

from fleetcore import examples as ex
from fleetcore.plans import (
    Option,
    OptionKind,
    PlanSettings,
    Weights,
    haversine_km,
    rank_options,
)


def ranked():
    return rank_options(ex.BREAKDOWN_INCIDENT, ex.PLAN_OPTIONS)


def test_worked_example_order():
    order = [(r.rank, r.option.option_id) for r in ranked()]
    assert order[:4] == [
        (1, "own-EX-11"),
        (2, "rent-vendor-a"),
        (3, "rent-vendor-b"),
        (4, "repair-wait"),
    ]
    assert {r.option.option_id for r in ranked() if r.rank is None} == {"own-EX-03", "own-WX-02"}


def test_cost_breakdown_of_top_option():
    top = ranked()[0]
    assert top.direct_cost == pytest.approx(24 * 68 + 450)
    assert top.idle_crew_cost == pytest.approx(top.delay_h * 210, abs=1)
    assert top.penalty_exposure == 0
    assert top.score == pytest.approx(0.99)


def test_penalty_beyond_schedule_float():
    repair = next(r for r in ranked() if r.option.option_id == "repair-wait")
    assert repair.delay_h == 30
    assert repair.penalty_exposure == pytest.approx((30 - 8) / 24 * 3000)


def test_exclusion_reasons_are_explained():
    reasons = {r.option.option_id: r.reasons for r in ranked() if not r.feasible}
    assert "service due" in reasons["own-EX-03"][0]
    assert "capacity 18" in reasons["own-WX-02"][0]


def test_wrong_class_unavailable_and_route():
    bad = [
        Option("a", OptionKind.OWNED_SUBSTITUTE, "dozer", "dozer", 30),
        Option("b", OptionKind.RENTAL, "busy", "excavator_crawler", 30, available=False),
        Option("c", OptionKind.RENTAL, "bridge", "excavator_crawler", 30, truck_route_ok=False),
    ]
    out = rank_options(ex.BREAKDOWN_INCIDENT, bad)
    assert all(not r.feasible for r in out)
    assert "cannot do" in out[0].reasons[0]
    assert "not available" in out[1].reasons[0]
    assert "truck-compatible" in out[2].reasons[0]


def test_weights_change_the_winner():
    fast_cheap = Option(
        "fast",
        OptionKind.RENTAL,
        "fast pricey",
        "excavator_crawler",
        22,
        daily_rate=1400,
        lead_time_h=1,
        reliability=0.9,
    )
    slow_cheap = Option(
        "slow",
        OptionKind.RENTAL,
        "slow cheap",
        "excavator_crawler",
        22,
        daily_rate=300,
        lead_time_h=6,
        reliability=0.9,
    )
    inc = dataclasses.replace(ex.BREAKDOWN_INCIDENT, crew_cost_per_h=0, penalty_per_day=0)
    by_cost = rank_options(inc, [fast_cheap, slow_cheap], PlanSettings(weights=Weights(1, 0, 0)))
    by_time = rank_options(inc, [fast_cheap, slow_cheap], PlanSettings(weights=Weights(0, 1, 0)))
    assert by_cost[0].option.option_id == "slow"
    assert by_time[0].option.option_id == "fast"


def test_zero_weights_rejected():
    with pytest.raises(ValueError, match="positive"):
        Weights(0, 0, 0).normalised()


def test_single_option_scores_by_risk_only():
    (only,) = rank_options(ex.BREAKDOWN_INCIDENT, ex.PLAN_OPTIONS[:1])
    assert only.rank == 1
    assert only.score == pytest.approx(1 - 0.2 * 0.05)


def test_haversine_known_distance():
    # Budapest -> Vienna centre, roughly 214 km great-circle
    assert haversine_km(47.4979, 19.0402, 48.2082, 16.3738) == pytest.approx(214, abs=3)
