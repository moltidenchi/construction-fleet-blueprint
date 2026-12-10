"""Default alert rule catalogue shipped to every tenant (editable per tenant).

A subset of the full catalogue in ``docs/blueprint.md`` (section 9); enough to exercise each
severity, duration, schedule, cost-model and escalation path in tests and in the
API demo.
"""

from __future__ import annotations

from datetime import time
from decimal import Decimal

from .alerts import Condition, CostModel, EscalationStep, Rule, Severity

CRITICAL_CHAIN = (
    EscalationStep(0, ("site_supervisor",)),
    EscalationStep(300, ("fleet_manager",)),
    EscalationStep(900, ("operations_director",)),
)

DEFAULT_RULES: tuple[Rule, ...] = (
    Rule(
        "engine_overheat",
        "Engine overheating",
        "telemetry",
        Severity.CRITICAL,
        (Condition("coolant_temp_c", ">=", 105),),
        {"en": "{asset_name} coolant at {coolant_temp_c:.0f} degC for over 2 min at {site}."},
        {"en": "Stop the machine safely, let it idle-cool, check coolant level and radiator."},
        CostModel(fixed=Decimal(2500)),  # avoided head-gasket / turbo damage, order of magnitude
        for_s=120,
        escalation=CRITICAL_CHAIN,
        notify=("operator", "site_supervisor"),
    ),
    Rule(
        "low_oil_pressure",
        "Low engine oil pressure",
        "telemetry",
        Severity.CRITICAL,
        (Condition("oil_pressure_kpa", "<", 100), Condition("engine_rpm", ">", 900)),
        {"en": "{asset_name} oil pressure {oil_pressure_kpa:.0f} kPa at {engine_rpm:.0f} rpm."},
        {"en": "Shut down now; do not restart until a mechanic has checked oil level and pump."},
        CostModel(fixed=Decimal(8000)),
        for_s=10,
        escalation=CRITICAL_CHAIN,
        notify=("operator", "site_supervisor"),
    ),
    Rule(
        "red_stop_lamp",
        "Red stop lamp (DM1)",
        "dm1",
        Severity.CRITICAL,
        (Condition("red_stop_lamp", "==", 1),),
        {"en": "{asset_name} reports red stop lamp, SPN {spn:.0f} FMI {fmi:.0f}."},
        {"en": "Stop when safe and open the fault in the maintenance module."},
        CostModel(quantity_metric="expected_downtime_h", rate_key="downtime_cost_per_h"),
        escalation=CRITICAL_CHAIN,
    ),
    Rule(
        "excessive_idle",
        "Excessive idling",
        "engine_state",
        Severity.HIGH,
        (Condition("idle_min", ">=", 20),),
        {
            "en": "{asset_name} idled {idle_min:.0f} min at {site}; "
            "idle costs {currency} {idle_cost_per_h}/h.",
        },
        {"en": "Ask the operator to shut down, or release the machine if it is not needed."},
        CostModel(quantity_metric="idle_h", rate_key="idle_cost_per_h"),
        group_window_s=1800,
        cooldown_s=3600,
        auto_resolve=False,
    ),
    Rule(
        "after_hours_movement",
        "Movement outside approved hours",
        "position",
        Severity.CRITICAL,
        (Condition("speed_kmh", ">", 5),),
        {"en": "{asset_name} moving at {speed_kmh:.0f} km/h outside approved hours near {site}."},
        {"en": "Call the site contact; if unauthorised, enable immobiliser and notify police."},
        CostModel(rate_key="replacement_value"),  # exposure if the machine is stolen,
        active_window=(time(20, 0), time(6, 0)),
        escalation=CRITICAL_CHAIN,
        notify=("security", "fleet_manager"),
        suppress_in_maintenance=False,
    ),
    Rule(
        "stationary_fuel_loss",
        "Fuel loss while stationary",
        "fuel",
        Severity.HIGH,
        (Condition("fuel_drop_l", ">=", 25), Condition("speed_kmh", "<", 1)),
        {"en": "{asset_name} lost {fuel_drop_l:.0f} L with the engine off at {site}."},
        {"en": "Inspect the tank and cap; compare with the last refuelling record."},
        CostModel(quantity_metric="fuel_drop_l", rate_key="fuel_price"),
    ),
    Rule(
        "tracker_offline",
        "Tracker offline",
        "heartbeat_check",
        Severity.HIGH,
        (Condition("silence_min", ">=", 30),),
        {"en": "No data from {asset_name} for {silence_min:.0f} min (last site {site})."},
        {"en": "Check tracker power and coverage; send the installer if offline over 24 h."},
        cooldown_s=3600,
    ),
    Rule(
        "idle_rented_in",
        "Rented-in machine idle",
        "daily_utilisation",
        Severity.INFO,
        (Condition("engine_h", "<", 1), Condition("rented_in", "==", 1)),
        {"en": "Rented {asset_name} ran {engine_h:.1f} h today at {site}."},
        {"en": "Consider off-hiring; daily rental is {currency} {daily_rate}."},
        CostModel(rate_key="daily_rate"),
    ),
    Rule(
        "rental_cap_approaching",
        "Rental contract limit approaching",
        "contract",
        Severity.HIGH,
        (Condition("limit_used_pct", ">=", 80),),
        {"en": "{contract_ref} has used {limit_used_pct:.0f}% of its limit."},
        {"en": "Extend the contract, swap to an owned unit, or plan the return."},
        dedup_by=("contract_ref",),
        notify=("finance", "fleet_manager"),
    ),
)
