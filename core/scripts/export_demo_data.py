"""Export worked-example results from the tested core for the web prototype and docs.

Usage: uv run python scripts/export_demo_data.py ../prototype/src/data/core-results.json
The prototype renders these numbers verbatim, so the UI and the docs show exactly
what the tested Python engine computes.
"""

from __future__ import annotations

import json
import sys
from dataclasses import asdict, is_dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from enum import Enum
from pathlib import Path
from typing import Any

from fleetcore import billing, plans
from fleetcore import examples as ex
from fleetcore.alerts import AlertEngine, Event
from fleetcore.catalogue import DEFAULT_RULES


def _default(o: Any) -> Any:
    if isinstance(o, Decimal):
        return str(o)
    if isinstance(o, (date, datetime)):
        return o.isoformat()
    if isinstance(o, Enum):
        return o.value
    if isinstance(o, (set, frozenset, tuple)):
        return list(o)
    if is_dataclass(o) and not isinstance(o, type):
        return asdict(o)
    raise TypeError(type(o))


def alert_samples() -> list[dict[str, Any]]:
    t0 = datetime(2026, 3, 2, 7, 0, tzinfo=UTC)
    ctx = {
        "asset_name": "EX-07 22 t excavator",
        "asset_class": "excavator_crawler",
        "project_id": "P-12",
        "site": "Riverside Trench",
        "currency": "EUR",
        "idle_cost_per_h": 38,
        "fuel_price": 1.62,
        "downtime_cost_per_h": 260,
        "replacement_value": 180000,
    }
    eng = AlertEngine(list(DEFAULT_RULES), timezone="Europe/Budapest")
    for m in range(4):
        eng.process(
            Event(
                "telemetry",
                "EX-07",
                t0 + timedelta(minutes=m),
                {"coolant_temp_c": 104 + m * 2},
                ctx,
            )
        )
    eng.process(
        Event(
            "engine_state",
            "LD-03",
            t0 + timedelta(minutes=40),
            {"idle_min": 52, "idle_h": 52 / 60},
            ctx | {"asset_name": "LD-03 wheel loader", "idle_cost_per_h": 31},
        )
    )
    eng.process(
        Event(
            "fuel",
            "GN-02",
            t0 + timedelta(minutes=55),
            {"fuel_drop_l": 61, "speed_kmh": 0},
            ctx | {"asset_name": "GN-02 100 kVA generator", "site": "Logistics Park"},
        )
    )
    eng.tick(t0 + timedelta(minutes=20))
    return [
        {
            "alert_id": a.alert_id,
            "rule_id": a.rule_id,
            "severity": a.severity.value,
            "asset_id": a.asset_id,
            "explanation": a.explanation,
            "estimated_cost": str(a.estimated_cost),
            "recommended_action": a.recommended_action,
            "escalation_level": a.escalation_level,
            "history": [
                {"at": h.at.isoformat(), "action": h.action, "note": h.note} for h in a.history
            ],
        }
        for a in eng.alerts.values()
    ]


def main(out: Path) -> None:
    invoice = billing.rate_rental(ex.WEEK_USAGE, ex.EXCAVATOR_20T, ex.ON_HIRE)
    rec = billing.reconcile_supplier_invoice(
        ex.SUPPLIER_INVOICE, ex.WEEK_USAGE, ex.EXCAVATOR_20T, ex.ON_HIRE
    )
    ranked = plans.rank_options(ex.BREAKDOWN_INCIDENT, ex.PLAN_OPTIONS)
    payload = {
        "generated_by": "core/scripts/export_demo_data.py",
        "rate_card": ex.EXCAVATOR_20T,
        "usage": ex.WEEK_USAGE,
        "invoice": {
            "lines": invoice.lines,
            "total": invoice.total,
            "billable_hours": invoice.billable_hours,
            "warnings": invoice.warnings,
        },
        "reconciliation": {
            "supplier_lines": ex.SUPPLIER_INVOICE,
            "supplier_total": rec.supplier_total,
            "expected_total": rec.expected_total,
            "overbilled": rec.overbilled,
            "disputed_total": rec.disputed_total,
            "discrepancies": rec.discrepancies,
        },
        "incident": ex.BREAKDOWN_INCIDENT,
        "options": ex.PLAN_OPTIONS,
        "ranking": [
            {
                "option_id": r.option.option_id,
                "rank": r.rank,
                "score": r.score,
                "feasible": r.feasible,
                "reasons": r.reasons,
                "distance_km": None if r.distance_km is None else round(r.distance_km, 1),
                "delay_h": r.delay_h,
                "direct_cost": r.direct_cost,
                "idle_crew_cost": r.idle_crew_cost,
                "penalty_exposure": r.penalty_exposure,
                "total_cost": round(r.total_cost, 2),
            }
            for r in ranked
        ],
        "alerts": alert_samples(),
    }
    out.write_text(json.dumps(payload, default=_default, indent=1) + "\n")
    print(f"wrote {out}")


if __name__ == "__main__":
    default = Path(__file__).resolve().parents[2] / "prototype/src/data/core-results.json"
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else default)
