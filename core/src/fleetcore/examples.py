"""Synthetic worked examples shared by tests, docs and the API (no real data)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal as D

from .billing import DayStatus, DayUsage, RateCard, SupplierLine
from .plans import Incident, Option, OptionKind

ON_HIRE = date(2026, 3, 2)  # Monday

EXCAVATOR_20T = RateCard(
    currency="EUR",
    hourly_rate=D(95),
    daily_rate=D(620),
    weekly_rate=D(2480),
    monthly_rate=D(7440),
    shift_hours=D(8),
    min_billable_hours=D(4),
    overtime_multiplier=D("1.5"),
    standby_pct=D(50),
    idle_allowance_pct=D(25),
)


def _d(day: int) -> date:
    return date(2026, 3, day)


WEEK_USAGE: list[DayUsage] = [
    DayUsage(_d(2), DayStatus.WORKING, D("7.0"), D("3.0"), ("L000101",)),
    DayUsage(_d(3), DayStatus.WORKING, D("6.0"), D("1.0"), ("L000102",)),
    DayUsage(_d(4), DayStatus.STANDBY, evidence=("L000103", "weather:wind-gust-17ms")),
    DayUsage(_d(5), DayStatus.WORKING, D("2.0"), D("0.5"), ("L000104",)),
    DayUsage(_d(6), DayStatus.WORKING, D("8.0"), D("1.0"), ("L000105",)),
    DayUsage(_d(7), DayStatus.WORKING, D(0), D(0), ("L000106",)),
    DayUsage(_d(8), DayStatus.WORKING, D(0), D(0), ("L000107",)),
    DayUsage(_d(9), DayStatus.BREAKDOWN, evidence=("L000108", "dm1:SPN110-FMI0")),
]

SUPPLIER_INVOICE: list[SupplierLine] = [
    SupplierLine("S-101", _d(2), "base", D(8), D(95), D(620)),
    SupplierLine("S-102", _d(2), "overtime", D(2), D("142.50"), D(285)),
    SupplierLine("S-103", _d(3), "base", D(7), D(95), D(665)),
    SupplierLine("S-104", _d(4), "base", D(8), D(95), D(620)),
    SupplierLine("S-105", _d(5), "base", D(4), D(95), D(380)),
    SupplierLine("S-106", _d(6), "base", D(8), D(95), D(620)),
    SupplierLine("S-107", _d(6), "overtime", D(1), D(150), D(150)),
    SupplierLine("S-108", _d(7), "base", D(8), D(95), D(620)),
    SupplierLine("S-109", _d(9), "base", D(8), D(95), D(620)),
    SupplierLine("S-110", _d(5), "base", D(4), D(95), D(380)),
]

# A 22 t excavator (EX-07) fails on a trench job; options to recover the task.
BREAKDOWN_INCIDENT = Incident(
    task_id="T-4471 trench section B",
    required_class="excavator_crawler",
    min_capacity=20,
    site_lat=47.4470,
    site_lon=19.0650,
    remaining_task_h=24,
    crew_cost_per_h=210,
    penalty_per_day=3000,
    schedule_float_h=8,
    compatible_classes=frozenset({"excavator_wheeled"}),
)

PLAN_OPTIONS: list[Option] = [
    Option(
        "own-EX-11",
        OptionKind.OWNED_SUBSTITUTE,
        "Own EX-11 (23 t) from depot north",
        "excavator_crawler",
        23,
        47.5650,
        19.1050,
        hourly_cost=68,
        transport_cost=450,
        lead_time_h=1.5,
        hours_to_service=140,
        reliability=0.95,
    ),
    Option(
        "own-EX-03",
        OptionKind.OWNED_SUBSTITUTE,
        "Own EX-03 (21 t) on project P-07",
        "excavator_crawler",
        21,
        47.4300,
        19.1800,
        hourly_cost=64,
        transport_cost=520,
        lead_time_h=2.0,
        hours_to_service=12,
        reliability=0.95,
    ),
    Option(
        "own-WX-02",
        OptionKind.OWNED_SUBSTITUTE,
        "Own WX-02 wheeled (18 t)",
        "excavator_wheeled",
        18,
        47.4720,
        19.0420,
        hourly_cost=60,
        lead_time_h=0.5,
    ),
    Option(
        "rent-vendor-a",
        OptionKind.RENTAL,
        "Vendor A 22 t, delivered",
        "excavator_crawler",
        22,
        47.4000,
        18.9000,
        daily_rate=640,
        transport_cost=380,
        lead_time_h=4,
        reliability=0.85,
    ),
    Option(
        "rent-vendor-b",
        OptionKind.RENTAL,
        "Vendor B 25 t, next morning",
        "excavator_crawler",
        25,
        47.6500,
        19.2500,
        daily_rate=590,
        transport_cost=420,
        lead_time_h=16,
        reliability=0.9,
    ),
    Option(
        "repair-wait",
        OptionKind.REPAIR_AND_WAIT,
        "Field repair of EX-07, then resume",
        hourly_cost=55,
        transport_cost=900,
        lead_time_h=30,
        reliability=0.6,
        note="cooling fan drive; part in stock at dealer",
    ),
]
