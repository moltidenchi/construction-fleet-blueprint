from datetime import UTC, datetime, time, timedelta
from decimal import Decimal

import pytest

from fleetcore.alerts import (
    AlertEngine,
    Condition,
    CostModel,
    EscalationStep,
    Event,
    Rule,
    Severity,
    Status,
)
from fleetcore.catalogue import DEFAULT_RULES

from .conftest import T0, at

CTX = {
    "asset_name": "EX-07 22t excavator",
    "asset_class": "excavator_crawler",
    "project_id": "P-12",
    "site": "Riverside trench",
    "idle_cost_per_h": 38.0,
    "fuel_price": 1.62,
    "currency": "EUR",
    "replacement_value": 180000,
    "downtime_cost_per_h": 260,
}


def engine(**kw) -> AlertEngine:
    return AlertEngine(list(DEFAULT_RULES), **kw)


def temp(minutes: float, value: float, asset: str = "EX-07", ctx=None) -> Event:
    return Event("telemetry", asset, at(minutes), {"coolant_temp_c": value}, ctx or CTX)


class TestDurationAndExplanation:
    def test_overheat_needs_two_minutes(self):
        e = engine()
        assert e.process(temp(0, 108)) == []
        assert e.process(temp(1, 109)) == []
        out = e.process(temp(2, 110))
        assert len(out) == 1
        alert = e.alerts[out[0].alert_id]
        assert alert.severity is Severity.CRITICAL
        assert "coolant at 110 degC" in alert.explanation
        assert "Riverside trench" in alert.explanation
        assert alert.estimated_cost == Decimal("2500.00")
        assert "Stop the machine" in alert.recommended_action
        assert out[0].recipients == ("operator", "site_supervisor")

    def test_condition_dropping_resets_duration(self):
        e = engine()
        e.process(temp(0, 108))
        e.process(temp(1, 95))
        e.process(temp(2, 108))
        assert e.process(temp(3, 108)) == []

    def test_missing_metric_never_matches(self):
        e = engine()
        e.process(Event("telemetry", "EX-07", at(0), {}, CTX))
        assert e.alerts == {}

    def test_missing_template_values_render_na(self):
        e = engine()
        e.process(Event("telemetry", "EX-07", at(0), {"coolant_temp_c": 110}, {}))
        out = e.process(Event("telemetry", "EX-07", at(3), {"coolant_temp_c": 110}, {}))
        assert "n/a" in out[0].text

    def test_idle_cost_estimate(self):
        e = engine()
        e.process(Event("engine_state", "EX-07", at(0), {"idle_min": 45, "idle_h": 0.75}, CTX))
        (alert,) = e.alerts.values()
        assert alert.estimated_cost == Decimal("28.50")
        assert "idled 45 min" in alert.explanation


class TestDedupCooldownGrouping:
    def test_dedup_counts_repeats(self):
        e = engine()
        for m in range(0, 10):
            e.process(temp(m, 110))
        (alert,) = e.alerts.values()
        assert alert.count == 8  # fires at minute 2, then 7 repeats
        assert sum(1 for n in e.outbox if n.reason == "new") == 1

    def test_auto_resolve_then_cooldown(self):
        e = engine()
        e.process(temp(0, 110))
        e.process(temp(2, 110))
        e.process(temp(3, 90))  # clears -> auto resolve
        (alert,) = e.alerts.values()
        assert alert.status is Status.RESOLVED
        e.process(temp(4, 110))
        e.process(temp(6, 110))  # duration met again but within 15 min cooldown
        assert len(e.alerts) == 1
        assert e.suppressed[-1][2] == "cooldown"
        e.process(temp(20, 110))
        e.process(temp(22, 110))
        assert len(e.alerts) == 2

    def test_grouping_same_project_one_notification(self):
        e = engine()
        for asset in ("EX-07", "EX-09", "LD-02"):
            e.process(Event("engine_state", asset, at(1), {"idle_min": 30, "idle_h": 0.5}, CTX))
        groups = {a.group_id for a in e.alerts.values()}
        assert len(e.alerts) == 3
        assert len(groups) == 1
        assert sum(1 for n in e.outbox if n.reason == "new") == 1

    def test_grouping_respects_project(self):
        e = engine()
        e.process(Event("engine_state", "EX-07", at(1), {"idle_min": 30}, CTX))
        e.process(
            Event("engine_state", "EX-09", at(2), {"idle_min": 30}, CTX | {"project_id": "P-99"})
        )
        assert len({a.group_id for a in e.alerts.values()}) == 2

    def test_dedup_by_context_field(self):
        e = engine()
        ev = {"limit_used_pct": 85}
        e.process(Event("contract", "EX-07", at(0), ev, {"contract_ref": "RC-1"}))
        e.process(Event("contract", "EX-08", at(1), ev, {"contract_ref": "RC-1"}))
        e.process(Event("contract", "EX-08", at(1), ev, {"contract_ref": "RC-2"}))
        assert len(e.alerts) == 2


class TestSuppression:
    def test_maintenance_window(self):
        e = engine()
        e.add_maintenance_window("EX-07", at(-10), at(60))
        e.process(temp(0, 110))
        e.process(temp(3, 110))
        assert e.alerts == {}
        assert e.suppressed[-1][2] == "maintenance window"

    def test_security_rule_ignores_maintenance_and_uses_schedule(self):
        e = engine(timezone="Europe/Budapest")
        e.add_maintenance_window("EX-07", at(-600), at(6000))
        day = datetime(2026, 3, 2, 11, 0, tzinfo=UTC)  # 12:00 local
        night = datetime(2026, 3, 2, 22, 30, tzinfo=UTC)  # 23:30 local
        e.process(Event("position", "EX-07", day, {"speed_kmh": 20}, CTX))
        assert e.alerts == {}
        assert e.suppressed[-1][2] == "outside rule schedule"
        e.process(Event("position", "EX-07", night, {"speed_kmh": 20}, CTX))
        (alert,) = e.alerts.values()
        assert alert.estimated_cost == Decimal("180000.00")

    def test_scope_by_asset_class(self):
        rule = Rule(
            "gen_low_fuel",
            "Generator low fuel",
            "telemetry",
            Severity.HIGH,
            (Condition("fuel_pct", "<", 15),),
            {"en": "low"},
            {"en": "refuel"},
            asset_classes=frozenset({"generator"}),
        )
        e = AlertEngine([rule])
        e.process(Event("telemetry", "EX-07", at(0), {"fuel_pct": 5}, CTX))
        assert e.alerts == {}
        e.process(Event("telemetry", "GN-01", at(0), {"fuel_pct": 5}, {"asset_class": "generator"}))
        assert len(e.alerts) == 1


class TestEscalationAndLifecycle:
    def _critical(self) -> tuple[AlertEngine, str]:
        e = engine()
        e.process(temp(0, 110))
        out = e.process(temp(2, 110))
        return e, out[0].alert_id

    def test_escalation_chain_until_ack(self):
        e, aid = self._critical()
        start = at(2)
        assert [n.reason for n in e.tick(start)] == ["escalation"]  # step 0 at 0 s
        assert e.tick(start + timedelta(minutes=4)) == []
        out = e.tick(start + timedelta(minutes=5))
        assert out[0].recipients == ("fleet_manager",)
        e.acknowledge(aid, "fm-1", start + timedelta(minutes=6))
        assert e.tick(start + timedelta(minutes=20)) == []
        assert e.alerts[aid].escalation_level == 2

    def test_late_tick_fires_all_due_steps_once(self):
        e, aid = self._critical()
        out = [n for n in e.tick(at(2) + timedelta(hours=1)) if n.alert_id == aid]
        assert [n.recipients for n in out] == [
            ("site_supervisor",),
            ("fleet_manager",),
            ("operations_director",),
        ]
        assert [n for n in e.tick(at(2) + timedelta(hours=2)) if n.alert_id == aid] == []

    def test_critical_cannot_be_snoozed_unacked(self):
        e, aid = self._critical()
        with pytest.raises(ValueError, match="acknowledged"):
            e.snooze(aid, "u", at(3), 30)
        e.acknowledge(aid, "u", at(3))
        e.snooze(aid, "u", at(3), 30)
        assert e.alerts[aid].status is Status.SNOOZED
        out = [n for n in e.tick(at(34)) if n.alert_id == aid]
        assert [(n.reason, n.recipients) for n in out] == [("escalation", ("site_supervisor",))]
        assert e.alerts[aid].status is Status.OPEN
        later = [n for n in e.tick(at(39)) if n.alert_id == aid]
        assert [n.recipients for n in later] == [("fleet_manager",)]

    def test_high_snooze_expiry_notifies(self):
        e = engine()
        e.process(Event("fuel", "EX-07", at(0), {"fuel_drop_l": 40, "speed_kmh": 0}, CTX))
        (alert,) = e.alerts.values()
        e.snooze(alert.alert_id, "u", at(1), 10)
        out = [n.reason for n in e.tick(at(12)) if n.alert_id == alert.alert_id]
        assert out == ["snooze_expired"]

    def test_snooze_bounds(self):
        e, aid = self._critical()
        e.acknowledge(aid, "u", at(3))
        with pytest.raises(ValueError, match="between"):
            e.snooze(aid, "u", at(3), 0)

    def test_audit_trail(self):
        e, aid = self._critical()
        e.assign(aid, "fm-1", at(3), "mech-4")
        e.comment(aid, "mech-4", at(4), "fan belt broken")
        e.acknowledge(aid, "mech-4", at(5))
        e.resolve(aid, "mech-4", at(50), "belt replaced")
        actions = [h.action for h in e.alerts[aid].history]
        assert actions == [
            "opened",
            "notified:new",
            "assigned",
            "comment",
            "acknowledged",
            "resolved",
        ]
        with pytest.raises(ValueError, match="resolved"):
            e.acknowledge(aid, "x", at(51))
        with pytest.raises(KeyError):
            e.resolve("A99999", "x", at(51))

    def test_high_reminders(self):
        e = engine()
        e.process(Event("fuel", "EX-07", at(0), {"fuel_drop_l": 40, "speed_kmh": 0}, CTX))
        (alert,) = e.alerts.values()
        assert alert.estimated_cost == Decimal("64.80")
        assert "lost 40 L" in alert.explanation
        mine = lambda out: [n.reason for n in out if n.alert_id == alert.alert_id]  # noqa: E731
        assert mine(e.tick(at(10))) == []
        assert mine(e.tick(at(31))) == ["reminder"]
        e.acknowledge(alert.alert_id, "u", at(32))
        assert mine(e.tick(at(90))) == []

    def test_quiet_hours_defer_high_but_not_critical(self):
        e = engine(timezone="UTC", quiet_hours=(time(6, 0), time(8, 0)))  # T0 is 07:00 UTC
        e.process(Event("fuel", "EX-07", at(0), {"fuel_drop_l": 40, "speed_kmh": 0}, CTX))
        assert e.outbox == []
        e.process(temp(0, 110))
        e.process(temp(2, 110))
        assert len(e.outbox) == 1  # the critical one
        out = e.tick(T0.replace(hour=8, minute=1))
        assert any(n.reason == "deferred" for n in out)

    def test_info_goes_to_digest_only(self):
        e = engine()
        e.process(
            Event(
                "daily_utilisation",
                "RX-1",
                at(0),
                {"engine_h": 0.4, "rented_in": 1},
                CTX | {"daily_rate": 410},
            )
        )
        assert e.outbox == []
        (alert,) = e.digest()
        assert alert.estimated_cost == Decimal("410.00")


class TestOfflineDetection:
    def test_heartbeat_offline_then_recovers(self):
        e = engine()
        e.process(temp(0, 80))
        e.tick(at(20))
        assert e.alerts == {}
        e.tick(at(31))
        (alert,) = e.alerts.values()
        assert alert.rule_id == "tracker_offline"
        assert "No data from EX-07 22t excavator for 31 min" in alert.explanation
        e.process(temp(40, 80))
        e.tick(at(41))
        assert alert.status is Status.RESOLVED


class TestRuleValidation:
    def test_critical_requires_escalation(self):
        with pytest.raises(ValueError, match="escalation"):
            Rule("x", "x", "t", Severity.CRITICAL, (), {"en": "a"}, {"en": "b"})

    def test_english_required(self):
        with pytest.raises(ValueError, match="English"):
            Rule("x", "x", "t", Severity.INFO, (), {"de": "a"}, {"en": "b"})

    def test_bad_operator(self):
        with pytest.raises(ValueError, match="operator"):
            Condition("m", "=~", 1)

    def test_language_fallback(self):
        rule = Rule(
            "x",
            "x",
            "t",
            Severity.CRITICAL,
            (Condition("v", ">", 1),),
            {"en": "hot {v}", "hu": "forro {v}"},
            {"en": "act"},
            escalation=(EscalationStep(0, ("a",)),),
            cost=CostModel(fixed=Decimal(1)),
        )
        hu = AlertEngine([rule], language="hu")
        hu.process(Event("t", "A", at(0), {"v": 2}))
        assert next(iter(hu.alerts.values())).explanation == "forro 2"
        de = AlertEngine([rule], language="de")
        de.process(Event("t", "A", at(0), {"v": 2}))
        assert next(iter(de.alerts.values())).explanation == "hot 2"
