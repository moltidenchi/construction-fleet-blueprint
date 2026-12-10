"""Append-only, hash-chained hours ledger.

Usage is never edited. Corrections are new ``ADJUSTMENT`` entries that reference
the entry they correct, carry a reason, and only count once an ``APPROVAL`` entry
by a different user exists (four-eyes rule). Every entry includes the SHA-256 of
its predecessor, so any in-place tampering breaks :meth:`HoursLedger.verify`.
The same invariants are enforced in PostgreSQL (see ``docs/sql/schema.sql``):
UPDATE/DELETE are rejected by trigger and the chain is recomputed nightly.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, field
from datetime import datetime
from decimal import Decimal
from enum import StrEnum

GENESIS = "0" * 64


class EntryKind(StrEnum):
    USAGE = "usage"
    ADJUSTMENT = "adjustment"
    APPROVAL = "approval"
    REJECTION = "rejection"


class LedgerError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class LedgerEntry:
    seq: int
    entry_id: str
    asset_id: str
    kind: EntryKind
    period_start: datetime | None
    period_end: datetime | None
    productive_h: Decimal
    idle_h: Decimal
    source: str  # e.g. "j1939:65253", "aemp2", "manual"
    actor: str
    recorded_at: datetime
    reason: str = ""
    references: str | None = None  # entry_id this entry adjusts / approves
    evidence: tuple[str, ...] = ()  # raw reading / file ids
    idempotency_key: str | None = None
    prev_hash: str = GENESIS
    hash: str = ""

    def payload(self) -> str:
        d = asdict(self)
        d.pop("hash")
        return json.dumps(d, default=str, sort_keys=True, separators=(",", ":"))


def _digest(entry: LedgerEntry) -> str:
    return hashlib.sha256(entry.payload().encode()).hexdigest()


@dataclass(slots=True)
class HoursLedger:
    _entries: list[LedgerEntry] = field(default_factory=list)
    _by_key: dict[str, LedgerEntry] = field(default_factory=dict)

    @property
    def entries(self) -> tuple[LedgerEntry, ...]:
        return tuple(self._entries)

    def _append(self, **kw: object) -> LedgerEntry:
        key = kw.get("idempotency_key")
        if isinstance(key, str) and key in self._by_key:
            return self._by_key[key]  # retried ingestion: same result, no duplicate
        seq = len(self._entries) + 1
        prev = self._entries[-1].hash if self._entries else GENESIS
        draft = LedgerEntry(seq=seq, entry_id=f"L{seq:06d}", prev_hash=prev, **kw)  # type: ignore[arg-type]
        entry = LedgerEntry(**{**asdict(draft), "hash": _digest(draft)})
        self._entries.append(entry)
        if isinstance(key, str):
            self._by_key[key] = entry
        return entry

    def get(self, entry_id: str) -> LedgerEntry:
        for e in self._entries:
            if e.entry_id == entry_id:
                return e
        raise LedgerError(f"unknown entry {entry_id}")

    def record_usage(
        self,
        asset_id: str,
        start: datetime,
        end: datetime,
        productive_h: Decimal,
        idle_h: Decimal,
        *,
        source: str,
        actor: str,
        recorded_at: datetime,
        evidence: tuple[str, ...] = (),
        idempotency_key: str | None = None,
    ) -> LedgerEntry:
        if idempotency_key and idempotency_key in self._by_key:
            return self._by_key[idempotency_key]
        if end <= start:
            raise LedgerError("period end must be after start")
        if productive_h < 0 or idle_h < 0:
            raise LedgerError("usage hours cannot be negative")
        span_h = Decimal(str((end - start).total_seconds() / 3600))
        if productive_h + idle_h > span_h + Decimal("0.001"):
            raise LedgerError("engine hours exceed the wall-clock period")
        for e in self._entries:
            if (
                e.kind is EntryKind.USAGE
                and e.asset_id == asset_id
                and e.period_start is not None
                and e.period_end is not None
                and e.period_start < end
                and start < e.period_end
            ):
                raise LedgerError(f"period overlaps {e.entry_id}: usage would be double-counted")
        return self._append(
            asset_id=asset_id,
            kind=EntryKind.USAGE,
            period_start=start,
            period_end=end,
            productive_h=productive_h,
            idle_h=idle_h,
            source=source,
            actor=actor,
            recorded_at=recorded_at,
            evidence=evidence,
            idempotency_key=idempotency_key,
        )

    def propose_adjustment(
        self,
        references: str,
        delta_productive_h: Decimal,
        delta_idle_h: Decimal,
        *,
        reason: str,
        actor: str,
        recorded_at: datetime,
        evidence: tuple[str, ...] = (),
    ) -> LedgerEntry:
        target = self.get(references)
        if target.kind is not EntryKind.USAGE:
            raise LedgerError("adjustments must reference a usage entry")
        if not reason.strip():
            raise LedgerError("an adjustment needs a reason")
        eff_p, eff_i = self._effective_for(target.entry_id)
        if eff_p + delta_productive_h < 0 or eff_i + delta_idle_h < 0:
            raise LedgerError("adjustment would make hours negative")
        return self._append(
            asset_id=target.asset_id,
            kind=EntryKind.ADJUSTMENT,
            period_start=target.period_start,
            period_end=target.period_end,
            productive_h=delta_productive_h,
            idle_h=delta_idle_h,
            source="manual",
            actor=actor,
            recorded_at=recorded_at,
            reason=reason,
            references=references,
            evidence=evidence,
        )

    def _decide(self, adjustment_id: str, actor: str, at: datetime, approve: bool) -> LedgerEntry:
        adj = self.get(adjustment_id)
        if adj.kind is not EntryKind.ADJUSTMENT:
            raise LedgerError("only adjustments can be approved or rejected")
        if adj.actor == actor:
            raise LedgerError("four-eyes rule: the proposer cannot decide their own adjustment")
        if self.status(adjustment_id) != "pending":
            raise LedgerError("adjustment already decided")
        return self._append(
            asset_id=adj.asset_id,
            kind=EntryKind.APPROVAL if approve else EntryKind.REJECTION,
            period_start=None,
            period_end=None,
            productive_h=Decimal(0),
            idle_h=Decimal(0),
            source="manual",
            actor=actor,
            recorded_at=at,
            references=adjustment_id,
        )

    def approve(self, adjustment_id: str, *, actor: str, at: datetime) -> LedgerEntry:
        return self._decide(adjustment_id, actor, at, approve=True)

    def reject(self, adjustment_id: str, *, actor: str, at: datetime) -> LedgerEntry:
        return self._decide(adjustment_id, actor, at, approve=False)

    def status(self, adjustment_id: str) -> str:
        for e in self._entries:
            if e.references == adjustment_id and e.kind is EntryKind.APPROVAL:
                return "approved"
            if e.references == adjustment_id and e.kind is EntryKind.REJECTION:
                return "rejected"
        return "pending"

    def _effective_for(self, usage_id: str) -> tuple[Decimal, Decimal]:
        usage = self.get(usage_id)
        p, i = usage.productive_h, usage.idle_h
        for e in self._entries:
            if (
                e.kind is EntryKind.ADJUSTMENT
                and e.references == usage_id
                and self.status(e.entry_id) == "approved"
            ):
                p += e.productive_h
                i += e.idle_h
        return p, i

    def effective_usage(self, asset_id: str) -> list[tuple[LedgerEntry, Decimal, Decimal]]:
        """Usage entries with approved adjustments applied: what billing may rate."""
        return [
            (e, *self._effective_for(e.entry_id))
            for e in self._entries
            if e.kind is EntryKind.USAGE and e.asset_id == asset_id
        ]

    def evidence_for(self, usage_id: str) -> tuple[str, ...]:
        """Entry ids (usage + approved adjustments + approvals) behind a billed figure."""
        ids = [usage_id]
        for e in self._entries:
            if (
                e.kind is EntryKind.ADJUSTMENT
                and e.references == usage_id
                and self.status(e.entry_id) == "approved"
            ):
                ids.append(e.entry_id)
                ids.extend(
                    a.entry_id
                    for a in self._entries
                    if a.kind is EntryKind.APPROVAL and a.references == e.entry_id
                )
        return tuple(ids)

    def verify(self) -> bool:
        prev = GENESIS
        for i, e in enumerate(self._entries, start=1):
            if e.seq != i or e.prev_hash != prev or _digest(e) != e.hash:
                return False
            prev = e.hash
        return True
