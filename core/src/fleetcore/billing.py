"""Rental rating engine and rented-in supplier invoice reconciliation.

All money and hours use :class:`~decimal.Decimal` with explicit rounding so the
same inputs always produce the same cents. Every invoice line carries the
ledger entry ids (``evidence``) that justify it; cap and discount lines point at
the lines they adjust, so an auditor can walk from any amount to raw telemetry.

Rating order for each on-hire day (documented with worked examples in
``docs/blueprint.md``, section 8):

1. Status: ``off_hire`` and ``breakdown`` days are not chargeable; ``standby``
   days are charged at ``standby_pct`` of the daily rate.
2. Billable hours = productive hours + idle hours allowed by the idle policy.
3. Weekend days with zero billable hours are free unless ``bill_idle_weekends``.
4. Minimum billable hours lift a short working day.
5. Hours up to ``shift_hours`` are charged at the hourly rate, capped at the
   daily rate ("cheapest of"); hours above ``shift_hours`` are overtime at
   ``hourly_rate * overtime_multiplier`` and are never capped.
6. Base charges inside each 7-day block from the on-hire date are capped at the
   weekly rate, then each 28-day block at the monthly rate (if any).
7. An optional not-to-exceed amount caps the whole invoice.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from enum import StrEnum

CENT = Decimal("0.01")
ZERO = Decimal(0)


def money(x: Decimal) -> Decimal:
    return x.quantize(CENT, rounding=ROUND_HALF_UP)


class DayStatus(StrEnum):
    WORKING = "working"
    STANDBY = "standby"  # on site, available, customer ordered stand-down
    BREAKDOWN = "breakdown"  # supplier/owner fault: not chargeable
    OFF_HIRE = "off_hire"


class IdlePolicy(StrEnum):
    BILL_ALL = "bill_all"  # engine hours (productive + idle)
    PRODUCTIVE_ONLY = "productive_only"
    ALLOWANCE = "allowance"  # idle billable up to idle_allowance_pct of productive


@dataclass(frozen=True, slots=True)
class RateCard:
    currency: str
    hourly_rate: Decimal
    daily_rate: Decimal
    weekly_rate: Decimal
    monthly_rate: Decimal | None = None  # per 28-day block
    shift_hours: Decimal = Decimal(8)
    min_billable_hours: Decimal = Decimal(4)
    overtime_multiplier: Decimal = Decimal("1.5")
    standby_pct: Decimal = Decimal(50)
    idle_policy: IdlePolicy = IdlePolicy.ALLOWANCE
    idle_allowance_pct: Decimal = Decimal(25)
    bill_idle_weekends: bool = False
    not_to_exceed: Decimal | None = None
    contract_hour_limit: Decimal | None = None  # warn when approaching

    def __post_init__(self) -> None:
        if min(self.hourly_rate, self.daily_rate, self.weekly_rate) < 0:
            raise ValueError("rates must be non-negative")
        if self.min_billable_hours > self.shift_hours:
            raise ValueError("minimum billable hours cannot exceed the shift")


@dataclass(frozen=True, slots=True)
class DayUsage:
    day: date
    status: DayStatus
    productive_h: Decimal = ZERO
    idle_h: Decimal = ZERO
    evidence: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class InvoiceLine:
    line_no: int
    day: date | None
    kind: str  # base | overtime | standby | weekly_cap | monthly_cap | nte_cap | info
    description: str
    quantity: Decimal
    unit: str
    unit_price: Decimal
    amount: Decimal
    evidence: tuple[str, ...] = ()
    adjusts: tuple[int, ...] = ()


@dataclass(frozen=True, slots=True)
class Invoice:
    currency: str
    lines: tuple[InvoiceLine, ...]
    billable_hours: Decimal
    warnings: tuple[str, ...] = ()

    @property
    def total(self) -> Decimal:
        return money(sum((ln.amount for ln in self.lines), ZERO))


def billable_hours(u: DayUsage, card: RateCard) -> Decimal:
    if card.idle_policy is IdlePolicy.BILL_ALL:
        return u.productive_h + u.idle_h
    if card.idle_policy is IdlePolicy.PRODUCTIVE_ONLY:
        return u.productive_h
    allowed_idle = min(u.idle_h, u.productive_h * card.idle_allowance_pct / 100)
    return u.productive_h + allowed_idle


@dataclass(slots=True)
class _Builder:
    currency: str
    lines: list[InvoiceLine] = field(default_factory=list)

    def add(self, **kw: object) -> InvoiceLine:
        line = InvoiceLine(line_no=len(self.lines) + 1, **kw)  # type: ignore[arg-type]
        self.lines.append(line)
        return line


def _cap_blocks(
    b: _Builder,
    base_lines: list[InvoiceLine],
    start: date,
    block_days: int,
    cap: Decimal,
    kind: str,
    label: str,
) -> None:
    blocks: dict[int, list[InvoiceLine]] = defaultdict(list)
    for ln in base_lines:
        assert ln.day is not None
        blocks[(ln.day - start).days // block_days].append(ln)
    for idx in sorted(blocks):
        members = blocks[idx]
        # include earlier cap lines that already reduced this block's members
        reduced = sum(
            (
                c.amount
                for c in b.lines
                if c.kind.endswith("_cap") and set(c.adjusts) & {m.line_no for m in members}
            ),
            ZERO,
        )
        subtotal = sum((m.amount for m in members), ZERO) + reduced
        if subtotal > cap:
            b.add(
                day=None,
                kind=kind,
                description=f"{label} {idx + 1} capped at {cap} {b.currency}",
                quantity=Decimal(1),
                unit="cap",
                unit_price=money(cap - subtotal),
                amount=money(cap - subtotal),
                adjusts=tuple(m.line_no for m in members),
            )


def rate_rental(usage: list[DayUsage], card: RateCard, on_hire: date) -> Invoice:
    """Rate a hire period. ``usage`` holds one entry per calendar day on hire."""
    b = _Builder(card.currency)
    base_lines: list[InvoiceLine] = []
    warnings: list[str] = []
    total_billable = ZERO
    seen: set[date] = set()
    for u in sorted(usage, key=lambda x: x.day):
        if u.day in seen:
            raise ValueError(f"duplicate usage for {u.day}")
        if u.day < on_hire:
            raise ValueError(f"usage on {u.day} precedes on-hire date {on_hire}")
        seen.add(u.day)
        if u.status in (DayStatus.OFF_HIRE, DayStatus.BREAKDOWN):
            b.add(
                day=u.day,
                kind="info",
                description=f"{u.status.value.replace('_', ' ')}: not chargeable",
                quantity=ZERO,
                unit="day",
                unit_price=ZERO,
                amount=ZERO,
                evidence=u.evidence,
            )
            continue
        if u.status is DayStatus.STANDBY:
            price = money(card.daily_rate * card.standby_pct / 100)
            base_lines.append(
                b.add(
                    day=u.day,
                    kind="standby",
                    description=f"standby at {card.standby_pct}% of daily rate",
                    quantity=Decimal(1),
                    unit="day",
                    unit_price=price,
                    amount=price,
                    evidence=u.evidence,
                )
            )
            continue
        hours = billable_hours(u, card)
        if hours == 0 and u.day.weekday() >= 5 and not card.bill_idle_weekends:
            continue
        lifted = " (minimum applied)" if hours < card.min_billable_hours else ""
        hours = max(hours, card.min_billable_hours)
        total_billable += hours
        base_h = min(hours, card.shift_hours)
        ot_h = hours - base_h
        base_amount = money(min(base_h * card.hourly_rate, card.daily_rate))
        base_lines.append(
            b.add(
                day=u.day,
                kind="base",
                description=(
                    f"{base_h} h at {card.hourly_rate}/h, day cap {card.daily_rate}{lifted}"
                ),
                quantity=base_h,
                unit="h",
                unit_price=card.hourly_rate,
                amount=base_amount,
                evidence=u.evidence,
            )
        )
        if ot_h > 0:
            ot_price = money(card.hourly_rate * card.overtime_multiplier)
            b.add(
                day=u.day,
                kind="overtime",
                description=f"overtime above {card.shift_hours} h x{card.overtime_multiplier}",
                quantity=ot_h,
                unit="h",
                unit_price=ot_price,
                amount=money(ot_h * ot_price),
                evidence=u.evidence,
            )
    _cap_blocks(b, base_lines, on_hire, 7, card.weekly_rate, "weekly_cap", "week")
    if card.monthly_rate is not None:
        _cap_blocks(b, base_lines, on_hire, 28, card.monthly_rate, "monthly_cap", "4-week block")
    running = money(sum((ln.amount for ln in b.lines), ZERO))
    if card.not_to_exceed is not None and running > card.not_to_exceed:
        b.add(
            day=None,
            kind="nte_cap",
            description=f"contract not-to-exceed {card.not_to_exceed} {card.currency}",
            quantity=Decimal(1),
            unit="cap",
            unit_price=card.not_to_exceed - running,
            amount=card.not_to_exceed - running,
            adjusts=tuple(ln.line_no for ln in b.lines),
        )
        warnings.append("not-to-exceed reached: further usage is unbilled until extended")
    if card.contract_hour_limit is not None:
        used_pct = total_billable / card.contract_hour_limit * 100
        if used_pct >= 80:
            warnings.append(
                f"contract hour limit {used_pct.quantize(Decimal(1))}% used "
                f"({total_billable} of {card.contract_hour_limit} h)"
            )
    return Invoice(card.currency, tuple(b.lines), total_billable, tuple(warnings))


# ------------------------------------------------- supplier reconciliation


class Finding(StrEnum):
    OVERBILLED_HOURS = "overbilled_hours"
    BILLED_NOT_CHARGEABLE = "billed_not_chargeable_day"
    STANDBY_BILLED_AS_WORKING = "standby_billed_as_working"
    RATE_MISMATCH = "rate_mismatch"
    DAY_CAP_NOT_APPLIED = "day_cap_not_applied"
    DUPLICATE_LINE = "duplicate_line"
    NO_USAGE_EVIDENCE = "no_usage_evidence"
    CAP_NOT_APPLIED = "period_cap_not_applied"


@dataclass(frozen=True, slots=True)
class SupplierLine:
    ref: str
    day: date
    kind: str  # base | overtime | standby
    hours: Decimal
    unit_price: Decimal
    amount: Decimal


@dataclass(frozen=True, slots=True)
class Discrepancy:
    finding: Finding
    supplier_ref: str | None
    day: date | None
    disputed_amount: Decimal
    detail: str
    evidence: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class Reconciliation:
    supplier_total: Decimal
    expected_total: Decimal
    discrepancies: tuple[Discrepancy, ...]

    @property
    def disputed_total(self) -> Decimal:
        return money(sum((d.disputed_amount for d in self.discrepancies), ZERO))

    @property
    def overbilled(self) -> Decimal:
        return money(self.supplier_total - self.expected_total)


def reconcile_supplier_invoice(
    supplier: list[SupplierLine],
    usage: list[DayUsage],
    card: RateCard,
    on_hire: date,
    hour_tolerance: Decimal = Decimal("0.25"),
) -> Reconciliation:
    """Compare a rented-in supplier invoice with our own recorded usage.

    ``expected`` is what the contract rate card yields on our ledger. Each
    supplier line gets at most one finding whose ``disputed_amount`` is the
    line's overcharge (supplier amount - contract amount for that day and kind),
    so findings never double count. Whatever remains between the totals after
    line findings is attributed to weekly/monthly caps the supplier did not apply.
    """
    expected = rate_rental(usage, card, on_hire)
    by_day = {u.day: u for u in usage}
    exp_lines: dict[tuple[date, str], InvoiceLine] = {
        (ln.day, ln.kind): ln for ln in expected.lines if ln.day is not None
    }
    contract_price = {
        "base": card.hourly_rate,
        "overtime": money(card.hourly_rate * card.overtime_multiplier),
        "standby": money(card.daily_rate * card.standby_pct / 100),
    }
    found: list[Discrepancy] = []
    seen: set[tuple[date, str]] = set()

    def flag(
        f: Finding, s: SupplierLine, amount: Decimal, detail: str, ev: tuple[str, ...] = ()
    ) -> None:
        found.append(Discrepancy(f, s.ref, s.day, money(amount), detail, tuple(ev)))

    for s in supplier:
        if s.kind.endswith("_cap"):
            continue
        key = (s.day, s.kind)
        if key in seen:
            flag(Finding.DUPLICATE_LINE, s, s.amount, f"second {s.kind} line for {s.day}")
            continue
        seen.add(key)
        u = by_day.get(s.day)
        if u is None:
            flag(Finding.NO_USAGE_EVIDENCE, s, s.amount, "no on-hire record for this day")
            continue
        if u.status in (DayStatus.OFF_HIRE, DayStatus.BREAKDOWN):
            flag(
                Finding.BILLED_NOT_CHARGEABLE,
                s,
                s.amount,
                f"day recorded as {u.status.value}",
                u.evidence,
            )
            continue
        if u.status is DayStatus.STANDBY and s.kind != "standby":
            allowed = contract_price["standby"] if s.kind == "base" else ZERO
            if s.amount > allowed:
                flag(
                    Finding.STANDBY_BILLED_AS_WORKING,
                    s,
                    s.amount - allowed,
                    f"day recorded as standby (contract {allowed})",
                    u.evidence,
                )
            continue
        exp = exp_lines.get(key)
        exp_amount = exp.amount if exp is not None else ZERO
        exp_hours = exp.quantity if exp is not None else ZERO
        over = s.amount - exp_amount
        if over <= 0:
            continue
        if exp is None and s.kind != "standby":
            recorded = u.productive_h + u.idle_h
            flag(
                Finding.NO_USAGE_EVIDENCE,
                s,
                over,
                f"telemetry shows {recorded} engine h, so no {s.kind} charge applies",
                u.evidence,
            )
        elif s.kind != "standby" and s.hours > exp_hours + hour_tolerance:
            flag(
                Finding.OVERBILLED_HOURS,
                s,
                over,
                f"billed {s.hours} h, ledger supports {exp_hours} h",
                u.evidence,
            )
        elif s.unit_price != contract_price.get(s.kind, s.unit_price):
            flag(
                Finding.RATE_MISMATCH,
                s,
                over,
                f"unit price {s.unit_price} vs contract {contract_price[s.kind]}",
                u.evidence,
            )
        elif s.kind == "base" and s.amount > card.daily_rate:
            flag(
                Finding.DAY_CAP_NOT_APPLIED,
                s,
                over,
                f"{s.amount} exceeds the daily rate {card.daily_rate}",
                u.evidence,
            )
        # otherwise: hours within tolerance; not worth disputing

    supplier_total = money(sum((s.amount for s in supplier), ZERO))
    caps = [ln for ln in expected.lines if ln.kind.endswith("_cap")]
    supplier_capped = any(s.kind.endswith("_cap") for s in supplier)
    explained = sum((d.disputed_amount for d in found), ZERO)
    unexplained = money(supplier_total - expected.total - explained)
    if caps and not supplier_capped and unexplained > 0:
        found.append(
            Discrepancy(
                Finding.CAP_NOT_APPLIED,
                None,
                None,
                min(unexplained, money(-sum((c.amount for c in caps), ZERO))),
                "contract weekly/monthly caps reduce the charge; supplier lines are uncapped",
                tuple(f"expected-line:{c.line_no}" for c in caps),
            )
        )
    return Reconciliation(supplier_total, expected.total, tuple(found))
