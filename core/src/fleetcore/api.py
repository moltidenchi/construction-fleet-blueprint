"""FastAPI facade over the domain modules (stateless demo endpoints + OpenAPI).

Run: ``uv run uvicorn fleetcore.api:app --reload`` then open /docs.
In the platform these handlers live inside the modular monolith behind auth,
tenant resolution and rate limiting; here they are open for evaluation only.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Any
from zoneinfo import available_timezones

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator

from . import __version__, billing, hours, j1939, obd2, plans
from .alerts import AlertEngine, Event
from .catalogue import DEFAULT_RULES

app = FastAPI(
    title="fleetcore reference API",
    version=__version__,
    description=(
        "Decoding, hours classification, rental rating, supplier reconciliation, "
        "alert evaluation and alternative-plan ranking for a construction fleet "
        "platform. Synthetic data only."
    ),
)

Hex = Annotated[str, Field(pattern=r"^[0-9A-Fa-f ]+$", max_length=3600)]


class J1939Request(BaseModel):
    can_id: int = Field(ge=0, lt=1 << 29, description="29-bit identifier")
    data: Hex

    @field_validator("data")
    @classmethod
    def _even(cls, v: str) -> str:
        if len(v.replace(" ", "")) % 2:
            raise ValueError("hex string must have an even number of digits")
        return v


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "version": __version__}


@app.post("/decode/j1939")
def decode_j1939(req: J1939Request) -> dict[str, Any]:
    cid = j1939.CanId.parse(req.can_id)
    payload = bytes.fromhex(req.data.replace(" ", ""))
    head = {"pgn": cid.pgn, "source_address": cid.source_address, "priority": cid.priority}
    if cid.pgn == j1939.PGN_DM1:
        dm1 = j1939.decode_dm1(payload, cid.source_address)
        return head | {
            "acronym": "DM1",
            "lamps": {
                "malfunction_indicator": dm1.malfunction_indicator,
                "red_stop": dm1.red_stop,
                "amber_warning": dm1.amber_warning,
                "protect": dm1.protect,
            },
            "dtcs": [
                {
                    "spn": d.spn,
                    "fmi": d.fmi,
                    "fmi_text": j1939.FMI_DESCRIPTIONS.get(d.fmi, "reserved"),
                    "occurrence_count": d.occurrence_count,
                }
                for d in dm1.dtcs
            ],
        }
    try:
        frame = j1939.decode_pgn(cid.pgn, payload, cid.source_address)
    except KeyError as exc:
        raise HTTPException(422, f"PGN {cid.pgn} not in catalogue") from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return head | {
        "acronym": frame.acronym,
        "signals": {
            k: {"spn": s.spn, "value": s.value, "unit": s.unit, "raw": s.raw, "status": s.status}
            for k, s in frame.signals.items()
        },
    }


class Obd2Request(BaseModel):
    response: Hex = Field(examples=["41 0C 1A F8"])


@app.post("/decode/obd2")
def decode_obd2(req: Obd2Request) -> dict[str, Any]:
    try:
        raw = obd2.parse_hex(req.response)
        result = obd2.decode_mode01(raw)
    except (ValueError, KeyError) as exc:
        raise HTTPException(422, str(exc)) from exc
    if isinstance(result, frozenset):
        return {"supported_pids": sorted(result)}
    if isinstance(result, obd2.MonitorStatus):
        return {"mil_on": result.mil_on, "dtc_count": result.dtc_count}
    return {"pid": result.pid, "name": result.name, "value": result.value, "unit": result.unit}


class SampleIn(BaseModel):
    ts: datetime
    ignition: bool | None
    rpm: float | None = None
    load_pct: float | None = None
    speed_kmh: float | None = None
    valid: bool = True


class ClassifyRequest(BaseModel):
    samples: list[SampleIn] = Field(max_length=100_000)
    rules: dict[str, float | bool | None] = Field(default_factory=dict)


@app.post("/hours/classify")
def classify_hours(req: ClassifyRequest) -> dict[str, Any]:
    allowed = hours.HoursRules.__dataclass_fields__
    unknown = set(req.rules) - set(allowed)
    if unknown:
        raise HTTPException(422, f"unknown rule keys: {sorted(unknown)}")
    rules = hours.HoursRules(**req.rules)  # type: ignore[arg-type]
    summary = hours.classify([hours.Sample(**s.model_dump()) for s in req.samples], rules)
    return {
        "productive_h": summary.productive_h,
        "idle_h": summary.idle_h,
        "off_h": summary.off_h,
        "unknown_h": summary.unknown_h,
        "idle_ratio": round(summary.idle_ratio, 4),
        "excluded_samples": summary.excluded_samples,
        "intervals": [
            {"state": iv.state, "start": iv.start, "end": iv.end} for iv in summary.intervals
        ],
    }


class RateCardIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    currency: str = Field(min_length=3, max_length=3)
    hourly_rate: Decimal = Field(ge=0)
    daily_rate: Decimal = Field(ge=0)
    weekly_rate: Decimal = Field(ge=0)
    monthly_rate: Decimal | None = Field(default=None, ge=0)
    shift_hours: Decimal = Decimal(8)
    min_billable_hours: Decimal = Decimal(4)
    overtime_multiplier: Decimal = Decimal("1.5")
    standby_pct: Decimal = Decimal(50)
    idle_policy: billing.IdlePolicy = billing.IdlePolicy.ALLOWANCE
    idle_allowance_pct: Decimal = Decimal(25)
    bill_idle_weekends: bool = False
    not_to_exceed: Decimal | None = None
    contract_hour_limit: Decimal | None = None


class DayIn(BaseModel):
    day: date
    status: billing.DayStatus
    productive_h: Decimal = Field(default=Decimal(0), ge=0, le=24)
    idle_h: Decimal = Field(default=Decimal(0), ge=0, le=24)
    evidence: list[str] = Field(default_factory=list)


class RateRequest(BaseModel):
    on_hire: date
    card: RateCardIn
    usage: list[DayIn] = Field(max_length=1000)


def _card(c: RateCardIn) -> billing.RateCard:
    try:
        return billing.RateCard(**c.model_dump())
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


def _usage(days: list[DayIn]) -> list[billing.DayUsage]:
    return [
        billing.DayUsage(d.day, d.status, d.productive_h, d.idle_h, tuple(d.evidence)) for d in days
    ]


@app.post("/billing/rate")
def rate(req: RateRequest) -> dict[str, Any]:
    try:
        inv = billing.rate_rental(_usage(req.usage), _card(req.card), req.on_hire)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return {
        "currency": inv.currency,
        "total": inv.total,
        "billable_hours": inv.billable_hours,
        "warnings": list(inv.warnings),
        "lines": [_line(ln) for ln in inv.lines],
    }


def _line(ln: billing.InvoiceLine) -> dict[str, Any]:
    return {f: getattr(ln, f) for f in billing.InvoiceLine.__dataclass_fields__}


class SupplierLineIn(BaseModel):
    ref: str = Field(max_length=64)
    day: date
    kind: str = Field(pattern=r"^(base|overtime|standby|weekly_cap|monthly_cap)$")
    hours: Decimal = Field(ge=0, le=24)
    unit_price: Decimal
    amount: Decimal


class ReconcileRequest(RateRequest):
    supplier_lines: list[SupplierLineIn] = Field(max_length=2000)
    hour_tolerance: Decimal = Decimal("0.25")


@app.post("/billing/reconcile")
def reconcile(req: ReconcileRequest) -> dict[str, Any]:
    lines = [billing.SupplierLine(**s.model_dump()) for s in req.supplier_lines]
    try:
        rec = billing.reconcile_supplier_invoice(
            lines, _usage(req.usage), _card(req.card), req.on_hire, req.hour_tolerance
        )
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return {
        "supplier_total": rec.supplier_total,
        "expected_total": rec.expected_total,
        "overbilled": rec.overbilled,
        "disputed_total": rec.disputed_total,
        "discrepancies": [
            {
                "finding": d.finding,
                "supplier_ref": d.supplier_ref,
                "day": d.day,
                "disputed_amount": d.disputed_amount,
                "detail": d.detail,
                "evidence": list(d.evidence),
            }
            for d in rec.discrepancies
        ],
    }


class EventIn(BaseModel):
    event_type: str = Field(max_length=64)
    asset_id: str = Field(max_length=64)
    ts: datetime
    metrics: dict[str, float] = Field(default_factory=dict)
    context: dict[str, str | float] = Field(default_factory=dict)

    @field_validator("ts")
    @classmethod
    def _aware(cls, v: datetime) -> datetime:
        if v.tzinfo is None:
            raise ValueError("timestamps must include a UTC offset")
        return v


class AlertReplayRequest(BaseModel):
    events: list[EventIn] = Field(max_length=10_000)
    tick_at: datetime | None = None
    timezone: str = "UTC"

    @field_validator("timezone")
    @classmethod
    def _tz(cls, v: str) -> str:
        if v not in available_timezones():
            raise ValueError(f"unknown IANA time zone {v!r}")
        return v

    @field_validator("tick_at")
    @classmethod
    def _tick_aware(cls, v: datetime | None) -> datetime | None:
        if v is not None and v.tzinfo is None:
            raise ValueError("tick_at must include a UTC offset")
        return v


@app.post("/alerts/replay")
def replay_alerts(req: AlertReplayRequest) -> dict[str, Any]:
    """Replay events through the default rule catalogue (stateless, per request)."""
    engine = AlertEngine(list(DEFAULT_RULES), timezone=req.timezone)
    for e in sorted(req.events, key=lambda e: e.ts):
        engine.process(Event(e.event_type, e.asset_id, e.ts, e.metrics, e.context))
    if req.tick_at is not None:
        engine.tick(req.tick_at)
    return {
        "alerts": [
            {
                "alert_id": a.alert_id,
                "rule_id": a.rule_id,
                "severity": a.severity,
                "status": a.status,
                "asset_id": a.asset_id,
                "count": a.count,
                "group_id": a.group_id,
                "explanation": a.explanation,
                "estimated_cost": a.estimated_cost,
                "recommended_action": a.recommended_action,
                "escalation_level": a.escalation_level,
            }
            for a in engine.alerts.values()
        ],
        "notifications": [
            {
                "alert_id": n.alert_id,
                "reason": n.reason,
                "recipients": list(n.recipients),
                "at": n.at,
                "idempotency_key": n.idempotency_key,
            }
            for n in engine.outbox
        ],
        "suppressed": [{"at": t, "key": k, "reason": r} for t, k, r in engine.suppressed],
    }


@app.get("/alerts/rules")
def list_rules() -> list[dict[str, Any]]:
    return [
        {
            "rule_id": r.rule_id,
            "name": r.name,
            "event_type": r.event_type,
            "severity": r.severity,
            "conditions": [c.__repr__() for c in r.conditions],
            "for_s": r.for_s,
            "cooldown_s": r.cooldown_s,
            "escalation": [{"after_s": s.after_s, "notify": s.notify} for s in r.escalation],
        }
        for r in DEFAULT_RULES
    ]


class IncidentIn(BaseModel):
    task_id: str
    required_class: str
    min_capacity: float = Field(ge=0)
    site_lat: float = Field(ge=-90, le=90)
    site_lon: float = Field(ge=-180, le=180)
    remaining_task_h: float = Field(gt=0)
    crew_cost_per_h: float = Field(ge=0)
    penalty_per_day: float = Field(ge=0)
    schedule_float_h: float = Field(ge=0)
    compatible_classes: list[str] = Field(default_factory=list)


class OptionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    option_id: str
    kind: plans.OptionKind
    label: str
    asset_class: str | None = None
    capacity: float | None = None
    lat: float | None = Field(default=None, ge=-90, le=90)
    lon: float | None = Field(default=None, ge=-180, le=180)
    available: bool = True
    hourly_cost: float = Field(default=0, ge=0)
    daily_rate: float = Field(default=0, ge=0)
    transport_cost: float = Field(default=0, ge=0)
    lead_time_h: float = Field(default=0, ge=0)
    hours_to_service: float | None = None
    truck_route_ok: bool = True
    reliability: float = Field(default=0.9, ge=0, le=1)
    note: str = ""


class RankRequest(BaseModel):
    incident: IncidentIn
    options: list[OptionIn] = Field(min_length=1, max_length=500)
    weights: dict[str, float] = Field(default_factory=dict)


@app.post("/plans/rank")
def rank(req: RankRequest) -> list[dict[str, Any]]:
    inc = req.incident.model_dump()
    inc["compatible_classes"] = frozenset(inc["compatible_classes"])
    try:
        weights = plans.Weights(**req.weights)
        settings = plans.PlanSettings(weights=weights)
        ranked = plans.rank_options(
            plans.Incident(**inc), [plans.Option(**o.model_dump()) for o in req.options], settings
        )
    except (TypeError, ValueError) as exc:
        raise HTTPException(422, str(exc)) from exc
    return [
        {
            "option_id": r.option.option_id,
            "label": r.option.label,
            "kind": r.option.kind,
            "rank": r.rank,
            "score": r.score,
            "feasible": r.feasible,
            "reasons": list(r.reasons),
            "distance_km": None if r.distance_km is None else round(r.distance_km, 1),
            "delay_h": r.delay_h,
            "direct_cost": r.direct_cost,
            "idle_crew_cost": r.idle_crew_cost,
            "penalty_exposure": r.penalty_exposure,
            "total_cost": round(r.total_cost, 2),
        }
        for r in ranked
    ]
