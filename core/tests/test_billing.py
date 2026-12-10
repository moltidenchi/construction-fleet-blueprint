from datetime import date
from decimal import Decimal as D

import pytest

from fleetcore import examples as ex
from fleetcore.billing import (
    DayStatus,
    DayUsage,
    Finding,
    IdlePolicy,
    RateCard,
    SupplierLine,
    billable_hours,
    rate_rental,
    reconcile_supplier_invoice,
)

CARD = ex.EXCAVATOR_20T
MON = date(2026, 3, 2)


def one_day(p, i, card=CARD, day=MON, status=DayStatus.WORKING):
    return rate_rental([DayUsage(day, status, D(p), D(i), ("ev",))], card, day)


class TestDayRating:
    def test_overtime_on_top_of_day_cap(self):
        inv = one_day("7.0", "3.0")  # idle allowance 25% of 7 = 1.75 -> 8.75 h
        kinds = {ln.kind: ln for ln in inv.lines}
        assert kinds["base"].amount == D("620.00")
        assert kinds["overtime"].quantity == D("0.75")
        assert kinds["overtime"].amount == D("106.88")
        assert inv.total == D("726.88")

    def test_minimum_billable_hours(self):
        inv = one_day("2.0", "0.5")
        assert inv.lines[0].quantity == D(4)
        assert inv.total == D("380.00")
        assert "minimum applied" in inv.lines[0].description

    def test_hourly_below_day_cap(self):
        assert one_day("6", "0").total == D("570.00")

    @pytest.mark.parametrize(
        ("policy", "expected_hours"),
        [
            (IdlePolicy.BILL_ALL, D("10.0")),
            (IdlePolicy.PRODUCTIVE_ONLY, D("7.0")),
            (IdlePolicy.ALLOWANCE, D("8.75")),
        ],
    )
    def test_idle_policies(self, policy, expected_hours):
        card = RateCard(
            currency="EUR",
            hourly_rate=D(95),
            daily_rate=D(620),
            weekly_rate=D(2480),
            idle_policy=policy,
        )
        u = DayUsage(MON, DayStatus.WORKING, D("7.0"), D("3.0"))
        assert billable_hours(u, card) == expected_hours

    def test_standby_day(self):
        inv = one_day("0", "0", status=DayStatus.STANDBY)
        assert inv.total == D("310.00")
        assert inv.lines[0].kind == "standby"

    @pytest.mark.parametrize("status", [DayStatus.BREAKDOWN, DayStatus.OFF_HIRE])
    def test_not_chargeable_days(self, status):
        inv = one_day("8", "0", status=status)
        assert inv.total == 0
        assert inv.lines[0].kind == "info"
        assert inv.lines[0].evidence == ("ev",)

    def test_unused_weekend_is_free_but_used_weekend_is_billed(self):
        sat = date(2026, 3, 7)
        assert one_day("0", "0", day=sat).lines == ()
        assert one_day("3", "0", day=sat).total == D("380.00")

    def test_unused_weekday_hits_minimum(self):
        assert one_day("0", "0").total == D("380.00")

    def test_weekend_billing_option(self):
        card = RateCard(
            currency="EUR",
            hourly_rate=D(95),
            daily_rate=D(620),
            weekly_rate=D(2480),
            bill_idle_weekends=True,
        )
        assert one_day("0", "0", card=card, day=date(2026, 3, 7)).total == D("380.00")


class TestPeriodRating:
    def test_worked_example_week(self):
        inv = rate_rental(ex.WEEK_USAGE, CARD, ex.ON_HIRE)
        cap = [ln for ln in inv.lines if ln.kind == "weekly_cap"]
        assert len(cap) == 1
        assert cap[0].amount == D("-70.00")
        assert cap[0].adjusts == (1, 3, 4, 5, 6)
        assert inv.total == D("2729.38")
        assert inv.billable_hours == D("28.75")

    def test_every_rated_line_has_evidence_or_adjusts(self):
        inv = rate_rental(ex.WEEK_USAGE, CARD, ex.ON_HIRE)
        for ln in inv.lines:
            assert ln.evidence or ln.adjusts, ln

    def test_monthly_cap_after_weekly(self):
        days = [
            DayUsage(date.fromordinal(MON.toordinal() + i), DayStatus.WORKING, D(8), D(0), ("e",))
            for i in range(28)
        ]
        card = RateCard(
            currency="EUR",
            hourly_rate=D(95),
            daily_rate=D(620),
            weekly_rate=D(2480),
            monthly_rate=D(7000),
            bill_idle_weekends=True,
        )
        inv = rate_rental(days, card, MON)
        assert inv.total == D("7000.00")
        assert sum(1 for ln in inv.lines if ln.kind == "weekly_cap") == 4
        assert sum(1 for ln in inv.lines if ln.kind == "monthly_cap") == 1

    def test_not_to_exceed(self):
        card = RateCard(
            currency="EUR",
            hourly_rate=D(95),
            daily_rate=D(620),
            weekly_rate=D(2480),
            not_to_exceed=D(1000),
        )
        days = [
            DayUsage(MON, DayStatus.WORKING, D(8), D(0), ("a",)),
            DayUsage(date(2026, 3, 3), DayStatus.WORKING, D(8), D(0), ("b",)),
        ]
        inv = rate_rental(days, card, MON)
        assert inv.total == D(1000)
        assert any("not-to-exceed" in w for w in inv.warnings)

    def test_contract_hour_limit_warning(self):
        card = RateCard(
            currency="EUR",
            hourly_rate=D(95),
            daily_rate=D(620),
            weekly_rate=D(2480),
            contract_hour_limit=D(10),
        )
        inv = rate_rental([DayUsage(MON, DayStatus.WORKING, D(9), D(0))], card, MON)
        assert inv.warnings == ("contract hour limit 90% used (9 of 10 h)",)

    def test_duplicate_and_pre_hire_days_rejected(self):
        u = DayUsage(MON, DayStatus.WORKING, D(1), D(0))
        with pytest.raises(ValueError, match="duplicate"):
            rate_rental([u, u], CARD, MON)
        with pytest.raises(ValueError, match="precedes"):
            rate_rental([u], CARD, date(2026, 3, 3))

    def test_card_validation(self):
        with pytest.raises(ValueError, match="non-negative"):
            RateCard(currency="EUR", hourly_rate=D(-1), daily_rate=D(1), weekly_rate=D(1))
        with pytest.raises(ValueError, match="minimum"):
            RateCard(
                currency="EUR",
                hourly_rate=D(1),
                daily_rate=D(1),
                weekly_rate=D(1),
                min_billable_hours=D(9),
            )


class TestReconciliation:
    def test_worked_example(self):
        rec = reconcile_supplier_invoice(ex.SUPPLIER_INVOICE, ex.WEEK_USAGE, CARD, ex.ON_HIRE)
        assert rec.supplier_total == D("4960.00")
        assert rec.expected_total == D("2729.38")
        assert rec.overbilled == D("2230.62")
        assert rec.disputed_total == rec.overbilled  # every euro explained
        by_ref = {d.supplier_ref: (d.finding, d.disputed_amount) for d in rec.discrepancies}
        assert by_ref == {
            "S-102": (Finding.OVERBILLED_HOURS, D("178.12")),
            "S-103": (Finding.DAY_CAP_NOT_APPLIED, D("45.00")),
            "S-104": (Finding.STANDBY_BILLED_AS_WORKING, D("310.00")),
            "S-107": (Finding.RATE_MISMATCH, D("7.50")),
            "S-108": (Finding.NO_USAGE_EVIDENCE, D("620.00")),
            "S-109": (Finding.BILLED_NOT_CHARGEABLE, D("620.00")),
            "S-110": (Finding.DUPLICATE_LINE, D("380.00")),
            None: (Finding.CAP_NOT_APPLIED, D("70.00")),
        }

    def test_findings_carry_evidence(self):
        rec = reconcile_supplier_invoice(ex.SUPPLIER_INVOICE, ex.WEEK_USAGE, CARD, ex.ON_HIRE)
        for d in rec.discrepancies:
            if d.finding is not Finding.DUPLICATE_LINE:
                assert d.evidence

    def test_clean_invoice_has_no_findings(self):
        usage = [DayUsage(MON, DayStatus.WORKING, D(6), D(0), ("e",))]
        lines = [SupplierLine("S-1", MON, "base", D(6), D(95), D(570))]
        rec = reconcile_supplier_invoice(lines, usage, CARD, MON)
        assert rec.discrepancies == ()
        assert rec.overbilled == 0

    def test_hours_within_tolerance_not_disputed(self):
        usage = [DayUsage(MON, DayStatus.WORKING, D(6), D(0), ("e",))]
        lines = [SupplierLine("S-1", MON, "base", D("6.2"), D(95), D(589))]
        assert reconcile_supplier_invoice(lines, usage, CARD, MON).discrepancies == ()

    def test_day_without_any_record(self):
        usage = [DayUsage(MON, DayStatus.WORKING, D(6), D(0), ("e",))]
        lines = [SupplierLine("S-9", date(2026, 3, 3), "base", D(8), D(95), D(620))]
        rec = reconcile_supplier_invoice(lines, usage, CARD, MON)
        assert rec.discrepancies[0].finding is Finding.NO_USAGE_EVIDENCE

    def test_supplier_cap_lines_are_respected(self):
        lines = [*ex.SUPPLIER_INVOICE, SupplierLine("S-CAP", MON, "weekly_cap", D(0), D(0), D(-70))]
        rec = reconcile_supplier_invoice(lines, ex.WEEK_USAGE, CARD, ex.ON_HIRE)
        assert all(d.finding is not Finding.CAP_NOT_APPLIED for d in rec.discrepancies)
        assert rec.disputed_total == rec.overbilled
