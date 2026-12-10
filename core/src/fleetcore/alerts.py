"""Alert rules engine: no-code rules evaluated against normalised events.

A rule is plain data (event type, conditions, duration, scope, schedule, cost
model, recommended action, escalation), so the UI can build it without code.
The engine is deterministic: every method takes an explicit timestamp, which
makes it replayable from the event log and easy to test.

Lifecycle per dedup key: pending (condition true, ``for_s`` not yet elapsed) ->
open -> acked / snoozed -> resolved. Suppression reasons (maintenance window,
cooldown, outside schedule) are recorded rather than dropped silently.
Notifications are emitted to an outbox with idempotency keys; a delivery worker
(not part of this module) sends them with retries, receipts and fallback.
"""

from __future__ import annotations

import operator
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, time, timedelta
from decimal import Decimal
from enum import StrEnum
from typing import Any
from zoneinfo import ZoneInfo


class Severity(StrEnum):
    CRITICAL = "critical"  # needs acknowledgment, escalates
    HIGH = "high"  # reminders until acknowledged
    INFO = "info"  # daily summary only


class Status(StrEnum):
    OPEN = "open"
    ACKED = "acked"
    SNOOZED = "snoozed"
    RESOLVED = "resolved"


ACTIVE = (Status.OPEN, Status.ACKED, Status.SNOOZED)

_OPS: dict[str, Callable[[float, float], bool]] = {
    ">": operator.gt,
    ">=": operator.ge,
    "<": operator.lt,
    "<=": operator.le,
    "==": operator.eq,
    "!=": operator.ne,
}


@dataclass(frozen=True, slots=True)
class Condition:
    metric: str
    op: str
    threshold: float

    def __post_init__(self) -> None:
        if self.op not in _OPS:
            raise ValueError(f"unsupported operator {self.op!r}")

    def holds(self, metrics: Mapping[str, float]) -> bool:
        value = metrics.get(self.metric)
        return value is not None and _OPS[self.op](value, self.threshold)


@dataclass(frozen=True, slots=True)
class CostModel:
    """cost = quantity x rate + fixed.

    quantity is ``metrics[quantity_metric]`` (1 if unset); rate is
    ``context[rate_key]`` (falls back to ``unit_price``).
    """

    quantity_metric: str | None = None
    rate_key: str | None = None
    unit_price: Decimal = Decimal(0)
    fixed: Decimal = Decimal(0)

    def estimate(self, metrics: Mapping[str, float], context: Mapping[str, Any]) -> Decimal:
        if self.rate_key is None and self.quantity_metric is None:
            return self.fixed.quantize(Decimal("0.01"))
        qty = Decimal(1)
        if self.quantity_metric is not None:
            qty = Decimal(str(metrics.get(self.quantity_metric, 0)))
        rate = self.unit_price
        if self.rate_key is not None:
            rate = Decimal(str(context.get(self.rate_key, self.unit_price)))
        return (qty * rate + self.fixed).quantize(Decimal("0.01"))


@dataclass(frozen=True, slots=True)
class EscalationStep:
    after_s: int
    notify: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Rule:
    rule_id: str
    name: str
    event_type: str
    severity: Severity
    conditions: tuple[Condition, ...]
    explanation: Mapping[str, str]  # language -> template ({metric}, {context}, {cost})
    recommended_action: Mapping[str, str]
    cost: CostModel = field(default_factory=CostModel)
    for_s: int = 0
    asset_classes: frozenset[str] | None = None
    projects: frozenset[str] | None = None
    active_window: tuple[time, time] | None = None  # local time; may wrap midnight
    cooldown_s: int = 900
    group_window_s: int = 0
    dedup_by: tuple[str, ...] = ("asset_id",)
    notify: tuple[str, ...] = ("fleet_manager",)
    escalation: tuple[EscalationStep, ...] = ()
    reminder_every_s: int = 1800
    suppress_in_maintenance: bool = True
    auto_resolve: bool = True

    def __post_init__(self) -> None:
        if "en" not in self.explanation or "en" not in self.recommended_action:
            raise ValueError("rules need at least an English explanation and action")
        if self.severity is Severity.CRITICAL and not self.escalation:
            raise ValueError("critical rules must define an escalation chain")


@dataclass(frozen=True, slots=True)
class Event:
    event_type: str
    asset_id: str
    ts: datetime
    metrics: Mapping[str, float] = field(default_factory=dict)
    context: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class AuditEntry:
    at: datetime
    action: str
    actor: str = "system"
    note: str = ""


@dataclass(slots=True)
class Alert:
    alert_id: str
    rule_id: str
    dedup_key: str
    group_id: str
    severity: Severity
    asset_id: str
    first_seen: datetime
    last_seen: datetime
    explanation: str
    estimated_cost: Decimal
    recommended_action: str
    status: Status = Status.OPEN
    count: int = 1
    assignee: str | None = None
    snoozed_until: datetime | None = None
    escalation_level: int = 0
    escalation_anchor: datetime | None = None  # clock for escalation steps
    last_notified: datetime | None = None
    history: list[AuditEntry] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class Notification:
    alert_id: str
    severity: Severity
    reason: str  # new | escalation | reminder | snooze_expired | deferred
    recipients: tuple[str, ...]
    at: datetime
    idempotency_key: str
    text: str


class _Missing:
    def __format__(self, spec: str) -> str:
        return "n/a"

    def __str__(self) -> str:
        return "n/a"


class _Fmt(dict[str, Any]):
    def __missing__(self, key: str) -> _Missing:
        return _Missing()


@dataclass(slots=True)
class AlertEngine:
    rules: list[Rule]
    timezone: str = "UTC"
    language: str = "en"
    quiet_hours: tuple[time, time] | None = None  # HIGH notifications deferred
    offline_after_s: int = 900
    alerts: dict[str, Alert] = field(default_factory=dict)
    outbox: list[Notification] = field(default_factory=list)
    suppressed: list[tuple[datetime, str, str]] = field(default_factory=list)
    _pending: dict[str, datetime] = field(default_factory=dict)
    _resolved_at: dict[str, datetime] = field(default_factory=dict)
    _maintenance: dict[str, list[tuple[datetime, datetime]]] = field(default_factory=dict)
    _heartbeat: dict[str, tuple[datetime, Mapping[str, Any]]] = field(default_factory=dict)
    _sent: set[str] = field(default_factory=set)
    _projects: dict[str, Any] = field(default_factory=dict)
    _seq: int = 0

    # ------------------------------------------------------------ helpers
    def _local(self, ts: datetime) -> time:
        return ts.astimezone(ZoneInfo(self.timezone)).time()

    @staticmethod
    def _in_window(t: time, window: tuple[time, time]) -> bool:
        start, end = window
        return start <= t < end if start <= end else t >= start or t < end

    def _active_for(self, key: str) -> Alert | None:
        for a in self.alerts.values():
            if a.dedup_key == key and a.status in ACTIVE:
                return a
        return None

    def _render(self, rule: Rule, event: Event, cost: Decimal) -> tuple[str, str]:
        values = _Fmt({**event.context, **event.metrics, "asset_id": event.asset_id})
        values["cost"] = f"{cost:,.2f}"
        values["currency"] = event.context.get("currency", "EUR")
        expl = rule.explanation.get(self.language, rule.explanation["en"])
        act = rule.recommended_action.get(self.language, rule.recommended_action["en"])
        return expl.format_map(values), act.format_map(values)

    def _notify(self, alert: Alert, reason: str, recipients: tuple[str, ...], at: datetime) -> None:
        if alert.severity is Severity.INFO:
            return
        quiet = self.quiet_hours and self._in_window(self._local(at), self.quiet_hours)
        if alert.severity is Severity.HIGH and quiet and reason != "deferred":
            alert.history.append(AuditEntry(at, "notification_deferred", note="quiet hours"))
            return
        key = f"{alert.alert_id}:{reason}:{alert.escalation_level}"
        if reason in ("reminder", "snooze_expired") or alert.escalation_anchor:
            key += f":{int(at.timestamp())}"
        if key in self._sent:
            return
        self._sent.add(key)
        alert.last_notified = at
        text = (
            f"[{alert.severity.value.upper()}] {alert.explanation} "
            f"Est. cost {alert.estimated_cost}. Action: {alert.recommended_action}"
        )
        self.outbox.append(
            Notification(alert.alert_id, alert.severity, reason, recipients, at, key, text)
        )
        alert.history.append(AuditEntry(at, f"notified:{reason}", note=",".join(recipients)))

    def _in_maintenance(self, asset_id: str, ts: datetime) -> bool:
        return any(s <= ts < e for s, e in self._maintenance.get(asset_id, []))

    # ------------------------------------------------------------ inputs
    def add_maintenance_window(self, asset_id: str, start: datetime, end: datetime) -> None:
        self._maintenance.setdefault(asset_id, []).append((start, end))

    def process(self, event: Event) -> list[Notification]:
        before = len(self.outbox)
        if event.event_type != "heartbeat_check":
            self._heartbeat[event.asset_id] = (event.ts, event.context)
        for rule in self.rules:
            if rule.event_type == event.event_type:
                self._evaluate(rule, event)
        return self.outbox[before:]

    def _in_scope(self, rule: Rule, event: Event) -> bool:
        if rule.asset_classes is not None and event.context.get("asset_class") not in (
            rule.asset_classes
        ):
            return False
        return rule.projects is None or event.context.get("project_id") in rule.projects

    def _evaluate(self, rule: Rule, event: Event) -> None:
        if not self._in_scope(rule, event):
            return
        parts = [rule.rule_id] + [
            str(event.asset_id if f == "asset_id" else event.context.get(f, ""))
            for f in rule.dedup_by
        ]
        key = "|".join(parts)
        if not all(c.holds(event.metrics) for c in rule.conditions):
            self._pending.pop(key, None)
            active = self._active_for(key)
            if active and rule.auto_resolve:
                self._close(active, event.ts, "system", "condition cleared")
            return
        started = self._pending.setdefault(key, event.ts)
        if (event.ts - started).total_seconds() < rule.for_s:
            return
        if rule.active_window and not self._in_window(self._local(event.ts), rule.active_window):
            self.suppressed.append((event.ts, key, "outside rule schedule"))
            return
        if rule.suppress_in_maintenance and self._in_maintenance(event.asset_id, event.ts):
            self.suppressed.append((event.ts, key, "maintenance window"))
            return
        active = self._active_for(key)
        if active is not None:
            active.count += 1
            active.last_seen = event.ts
            return
        last = self._resolved_at.get(key)
        if last is not None and (event.ts - last).total_seconds() < rule.cooldown_s:
            self.suppressed.append((event.ts, key, "cooldown"))
            return
        self._open(rule, event, key)

    def _open(self, rule: Rule, event: Event, key: str) -> None:
        self._seq += 1
        alert_id = f"A{self._seq:05d}"
        cost = rule.cost.estimate(event.metrics, event.context)
        explanation, action = self._render(rule, event, cost)
        group_id, grouped = alert_id, False
        if rule.group_window_s:
            project = event.context.get("project_id")
            for other in self.alerts.values():
                if (
                    other.rule_id == rule.rule_id
                    and other.status in ACTIVE
                    and self._project_of(other) == project
                    and (event.ts - other.first_seen).total_seconds() <= rule.group_window_s
                ):
                    group_id, grouped = other.group_id, True
                    break
        alert = Alert(
            alert_id,
            rule.rule_id,
            key,
            group_id,
            rule.severity,
            event.asset_id,
            event.ts,
            event.ts,
            explanation,
            cost,
            action,
        )
        alert.history.append(AuditEntry(event.ts, "opened", note=f"group {group_id}"))
        self.alerts[alert_id] = alert
        self._projects[alert_id] = event.context.get("project_id")
        # grouped HIGH alerts ride on the first notification; CRITICAL is always individual
        if not grouped or rule.severity is Severity.CRITICAL:
            self._notify(alert, "new", rule.notify, event.ts)

    def _project_of(self, alert: Alert) -> Any:
        return self._projects.get(alert.alert_id)

    def _rule(self, rule_id: str) -> Rule:
        return next(r for r in self.rules if r.rule_id == rule_id)

    # ------------------------------------------------------------ time
    def tick(self, now: datetime) -> list[Notification]:
        before = len(self.outbox)
        for asset_id, (seen, ctx) in list(self._heartbeat.items()):
            silence = (now - seen).total_seconds()
            self.process(
                Event("heartbeat_check", asset_id, now, {"silence_min": silence / 60}, ctx)
            )
        for alert in list(self.alerts.values()):
            rule = self._rule(alert.rule_id)
            if (
                alert.status is Status.SNOOZED
                and alert.snoozed_until
                and now >= alert.snoozed_until
            ):
                alert.status = Status.OPEN
                alert.snoozed_until = None
                alert.history.append(AuditEntry(now, "snooze_expired"))
                if alert.severity is Severity.CRITICAL:
                    # restart the chain: step 0 re-notifies, later steps follow on time
                    alert.escalation_anchor, alert.escalation_level = now, 0
                else:
                    self._notify(alert, "snooze_expired", rule.notify, now)
            if alert.status is not Status.OPEN:
                continue
            if alert.severity is Severity.CRITICAL:
                while alert.escalation_level < len(rule.escalation):
                    step = rule.escalation[alert.escalation_level]
                    anchor = alert.escalation_anchor or alert.first_seen
                    if (now - anchor).total_seconds() < step.after_s:
                        break
                    alert.escalation_level += 1
                    self._notify(alert, "escalation", step.notify, now)
            elif alert.severity is Severity.HIGH:
                quiet = self.quiet_hours and self._in_window(self._local(now), self.quiet_hours)
                if alert.last_notified is None and not quiet:
                    self._notify(alert, "deferred", rule.notify, now)
                elif (
                    alert.last_notified is not None
                    and (now - alert.last_notified).total_seconds() >= rule.reminder_every_s
                ):
                    self._notify(alert, "reminder", rule.notify, now)
        return self.outbox[before:]

    # ------------------------------------------------------------ user actions
    def _get(self, alert_id: str) -> Alert:
        if alert_id not in self.alerts:
            raise KeyError(f"unknown alert {alert_id}")
        return self.alerts[alert_id]

    def acknowledge(self, alert_id: str, actor: str, at: datetime, note: str = "") -> Alert:
        a = self._get(alert_id)
        if a.status is Status.RESOLVED:
            raise ValueError("alert already resolved")
        a.status = Status.ACKED
        a.history.append(AuditEntry(at, "acknowledged", actor, note))
        return a

    def snooze(self, alert_id: str, actor: str, at: datetime, minutes: int) -> Alert:
        a = self._get(alert_id)
        if a.severity is Severity.CRITICAL and a.status is not Status.ACKED:
            raise ValueError("critical alerts must be acknowledged before snoozing")
        if not 0 < minutes <= 24 * 60:
            raise ValueError("snooze between 1 minute and 24 hours")
        a.status = Status.SNOOZED
        a.snoozed_until = at + timedelta(minutes=minutes)
        a.history.append(AuditEntry(at, "snoozed", actor, f"{minutes} min"))
        return a

    def assign(self, alert_id: str, actor: str, at: datetime, assignee: str) -> Alert:
        a = self._get(alert_id)
        a.assignee = assignee
        a.history.append(AuditEntry(at, "assigned", actor, assignee))
        return a

    def comment(self, alert_id: str, actor: str, at: datetime, text: str) -> Alert:
        a = self._get(alert_id)
        a.history.append(AuditEntry(at, "comment", actor, text))
        return a

    def resolve(self, alert_id: str, actor: str, at: datetime, note: str = "") -> Alert:
        return self._close(self._get(alert_id), at, actor, note)

    def _close(self, a: Alert, at: datetime, actor: str, note: str) -> Alert:
        a.status = Status.RESOLVED
        self._resolved_at[a.dedup_key] = at
        a.history.append(AuditEntry(at, "resolved", actor, note))
        return a

    def digest(self) -> list[Alert]:
        """Informational alerts for the periodic summary."""
        return [
            a for a in self.alerts.values() if a.severity is Severity.INFO and a.status in ACTIVE
        ]
