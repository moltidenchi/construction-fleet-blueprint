import dataclasses
from decimal import Decimal as D

import pytest

from fleetcore.ledger import EntryKind, HoursLedger, LedgerError

from .conftest import at


@pytest.fixture
def ledger() -> HoursLedger:
    lg = HoursLedger()
    lg.record_usage(
        "EX-07",
        at(0),
        at(600),
        D("6.5"),
        D("2.0"),
        source="j1939:65253",
        actor="ingest",
        recorded_at=at(601),
        evidence=("raw:1001", "raw:1002"),
        idempotency_key="EX-07:2026-03-02",
    )
    return lg


def test_usage_is_chained_and_verifiable(ledger):
    e = ledger.entries[0]
    assert e.kind is EntryKind.USAGE
    assert e.prev_hash == "0" * 64
    assert len(e.hash) == 64
    assert ledger.verify()


def test_idempotent_ingest(ledger):
    again = ledger.record_usage(
        "EX-07",
        at(0),
        at(600),
        D("6.5"),
        D("2.0"),
        source="j1939:65253",
        actor="ingest",
        recorded_at=at(700),
        idempotency_key="EX-07:2026-03-02",
    )
    assert again == ledger.entries[0]
    assert len(ledger.entries) == 1


def test_overlap_rejected(ledger):
    with pytest.raises(LedgerError, match="double-counted"):
        ledger.record_usage(
            "EX-07", at(300), at(900), D(1), D(0), source="x", actor="ingest", recorded_at=at(901)
        )


def test_other_asset_same_period_ok(ledger):
    ledger.record_usage(
        "EX-08", at(0), at(600), D(1), D(0), source="x", actor="ingest", recorded_at=at(601)
    )
    assert len(ledger.entries) == 2


@pytest.mark.parametrize(
    ("p", "i", "msg"),
    [(D(-1), D(0), "negative"), (D(9), D(2), "exceed")],
)
def test_usage_validation(p, i, msg):
    with pytest.raises(LedgerError, match=msg):
        HoursLedger().record_usage(
            "A", at(0), at(600), p, i, source="x", actor="a", recorded_at=at(601)
        )


def test_period_must_be_positive():
    with pytest.raises(LedgerError, match="after start"):
        HoursLedger().record_usage(
            "A", at(10), at(10), D(0), D(0), source="x", actor="a", recorded_at=at(11)
        )


def test_adjustment_counts_only_after_four_eyes_approval(ledger):
    adj = ledger.propose_adjustment(
        "L000001",
        D("-1.5"),
        D("1.5"),
        reason="operator warm-up logged as productive",
        actor="dispatcher",
        recorded_at=at(700),
    )
    ((_, p, i),) = ledger.effective_usage("EX-07")
    assert (p, i) == (D("6.5"), D("2.0"))
    assert ledger.status(adj.entry_id) == "pending"

    with pytest.raises(LedgerError, match="four-eyes"):
        ledger.approve(adj.entry_id, actor="dispatcher", at=at(710))

    ledger.approve(adj.entry_id, actor="fleet_manager", at=at(720))
    ((_, p, i),) = ledger.effective_usage("EX-07")
    assert (p, i) == (D("5.0"), D("3.5"))
    assert ledger.evidence_for("L000001") == ("L000001", "L000002", "L000003")
    assert ledger.verify()

    with pytest.raises(LedgerError, match="already decided"):
        ledger.reject(adj.entry_id, actor="finance", at=at(730))


def test_rejected_adjustment_has_no_effect(ledger):
    adj = ledger.propose_adjustment(
        "L000001", D(-6), D(0), reason="dispute", actor="customer", recorded_at=at(700)
    )
    ledger.reject(adj.entry_id, actor="fleet_manager", at=at(710))
    assert ledger.status(adj.entry_id) == "rejected"
    assert ledger.effective_usage("EX-07")[0][1] == D("6.5")


def test_adjustment_rules(ledger):
    with pytest.raises(LedgerError, match="reason"):
        ledger.propose_adjustment("L000001", D(1), D(0), reason=" ", actor="a", recorded_at=at(1))
    with pytest.raises(LedgerError, match="negative"):
        ledger.propose_adjustment("L000001", D(-7), D(0), reason="x", actor="a", recorded_at=at(1))
    adj = ledger.propose_adjustment("L000001", D(1), D(0), reason="x", actor="a", recorded_at=at(1))
    with pytest.raises(LedgerError, match="usage entry"):
        ledger.propose_adjustment(
            adj.entry_id, D(1), D(0), reason="x", actor="a", recorded_at=at(2)
        )
    with pytest.raises(LedgerError, match="only adjustments"):
        ledger.approve("L000001", actor="b", at=at(3))
    with pytest.raises(LedgerError, match="unknown"):
        ledger.get("L999999")


def test_tampering_breaks_chain(ledger):
    ledger.propose_adjustment("L000001", D(1), D(0), reason="x", actor="a", recorded_at=at(1))
    tampered = dataclasses.replace(ledger.entries[0], productive_h=D("9.9"))
    ledger._entries[0] = tampered
    assert not ledger.verify()


def test_entries_are_frozen(ledger):
    with pytest.raises(dataclasses.FrozenInstanceError):
        ledger.entries[0].productive_h = D(0)  # type: ignore[misc]
