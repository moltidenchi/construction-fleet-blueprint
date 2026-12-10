from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

from fleetcore.api import app

client = TestClient(app)


def test_health_and_openapi():
    assert client.get("/health").json()["status"] == "ok"
    paths = client.get("/openapi.json").json()["paths"]
    for p in (
        "/decode/j1939",
        "/decode/obd2",
        "/hours/classify",
        "/billing/rate",
        "/billing/reconcile",
        "/alerts/replay",
        "/plans/rank",
        "/alerts/rules",
    ):
        assert p in paths


def test_decode_j1939_eec1():
    r = client.post("/decode/j1939", json={"can_id": 0x0CF00400, "data": "F07DAFE02E00F0FF"})
    assert r.status_code == 200
    assert r.json()["signals"]["engine_speed"]["value"] == 1500.0


def test_decode_j1939_dm1():
    r = client.post("/decode/j1939", json={"can_id": 0x18FECA00, "data": "14FF6E000003FFFF"})
    body = r.json()
    assert body["lamps"]["red_stop"] == "on"
    assert body["dtcs"][0]["spn"] == 110


@pytest.mark.parametrize(
    ("payload", "status"),
    [
        ({"can_id": 0x18FEE500, "data": "7260"}, 422),
        ({"can_id": 0x18123400, "data": "00" * 8}, 422),
        ({"can_id": 0x18FEE500, "data": "zz"}, 422),
        ({"can_id": 0x18FEE500, "data": "123"}, 422),
        ({"can_id": 1 << 29, "data": "00"}, 422),
    ],
)
def test_decode_j1939_errors(payload, status):
    assert client.post("/decode/j1939", json=payload).status_code == status


def test_decode_obd2():
    assert client.post("/decode/obd2", json={"response": "41 0C 1A F8"}).json()["value"] == 1726
    assert client.post("/decode/obd2", json={"response": "41 01 83 07 65 04"}).json() == {
        "mil_on": True,
        "dtc_count": 3,
    }
    assert (
        0x0C
        in client.post("/decode/obd2", json={"response": "41 00 BE 1F A8 13"}).json()[
            "supported_pids"
        ]
    )
    assert client.post("/decode/obd2", json={"response": "41 99 00"}).status_code == 422


def test_classify_hours():
    samples = [
        {"ts": f"2026-03-02T07:{m:02d}:00Z", "ignition": True, "rpm": 1800, "load_pct": 70}
        for m in range(0, 31)
    ] + [{"ts": "2026-03-02T07:31:00Z", "ignition": False}]
    r = client.post("/hours/classify", json={"samples": samples, "rules": {"min_state_s": 30}})
    assert r.json()["productive_h"] == pytest.approx(31 / 60, abs=1e-3)
    bad = client.post("/hours/classify", json={"samples": samples, "rules": {"nope": 1}})
    assert bad.status_code == 422


CARD = {"currency": "EUR", "hourly_rate": "95", "daily_rate": "620", "weekly_rate": "2480"}


def test_rate_and_reconcile():
    usage = [
        {
            "day": "2026-03-02",
            "status": "working",
            "productive_h": "7",
            "idle_h": "3",
            "evidence": ["L1"],
        }
    ]
    r = client.post("/billing/rate", json={"on_hire": "2026-03-02", "card": CARD, "usage": usage})
    assert r.status_code == 200
    assert r.json()["total"] == "726.88"
    rec = client.post(
        "/billing/reconcile",
        json={
            "on_hire": "2026-03-02",
            "card": CARD,
            "usage": usage,
            "supplier_lines": [
                {
                    "ref": "S1",
                    "day": "2026-03-02",
                    "kind": "base",
                    "hours": "8",
                    "unit_price": "95",
                    "amount": "620",
                },
                {
                    "ref": "S2",
                    "day": "2026-03-02",
                    "kind": "overtime",
                    "hours": "2",
                    "unit_price": "142.50",
                    "amount": "285",
                },
            ],
        },
    ).json()
    assert rec["overbilled"] == "178.12"
    assert rec["discrepancies"][0]["finding"] == "overbilled_hours"


def test_rate_validation():
    bad = {**CARD, "min_billable_hours": "10"}
    r = client.post("/billing/rate", json={"on_hire": "2026-03-02", "card": bad, "usage": []})
    assert r.status_code == 422
    r = client.post(
        "/billing/rate", json={"on_hire": "2026-03-02", "card": CARD | {"x": 1}, "usage": []}
    )
    assert r.status_code == 422


def test_alert_replay():
    ctx = {"asset_name": "EX-07", "site": "Riverside", "currency": "EUR"}
    events = [
        {
            "event_type": "telemetry",
            "asset_id": "EX-07",
            "ts": f"2026-03-02T07:0{m}:00Z",
            "metrics": {"coolant_temp_c": 110},
            "context": ctx,
        }
        for m in range(4)
    ]
    r = client.post("/alerts/replay", json={"events": events, "tick_at": "2026-03-02T07:30:00Z"})
    body = r.json()
    assert body["alerts"][0]["rule_id"] == "engine_overheat"
    assert body["alerts"][0]["escalation_level"] == 3
    reasons = [n["reason"] for n in body["notifications"]]
    assert reasons.count("escalation") == 3


def test_alert_replay_rejects_naive_timestamps_and_bad_tz():
    ev = {"event_type": "telemetry", "asset_id": "X", "ts": "2026-03-02T07:00:00"}
    assert client.post("/alerts/replay", json={"events": [ev]}).status_code == 422
    ok = {**ev, "ts": datetime(2026, 3, 2, tzinfo=UTC).isoformat()}
    r = client.post("/alerts/replay", json={"events": [ok], "timezone": "Mars/Olympus"})
    assert r.status_code == 422


def test_rules_listing():
    rules = client.get("/alerts/rules").json()
    assert any(r["rule_id"] == "tracker_offline" for r in rules)


def test_plans_rank():
    payload = {
        "incident": {
            "task_id": "T1",
            "required_class": "excavator_crawler",
            "min_capacity": 20,
            "site_lat": 47.5,
            "site_lon": 19.04,
            "remaining_task_h": 24,
            "crew_cost_per_h": 210,
            "penalty_per_day": 3000,
            "schedule_float_h": 8,
        },
        "options": [
            {
                "option_id": "a",
                "kind": "owned_substitute",
                "label": "A",
                "asset_class": "excavator_crawler",
                "capacity": 23,
                "lat": 47.56,
                "lon": 19.08,
                "hourly_cost": 68,
            },
            {
                "option_id": "b",
                "kind": "rental",
                "label": "B",
                "asset_class": "dozer",
                "capacity": 23,
                "daily_rate": 500,
            },
        ],
        "weights": {"cost": 0.5, "delay": 0.5, "risk": 0},
    }
    out = client.post("/plans/rank", json=payload).json()
    assert out[0]["option_id"] == "a"
    assert out[0]["rank"] == 1
    assert out[1]["feasible"] is False
    bad = client.post(
        "/plans/rank", json={**payload, "weights": {"cost": 0, "delay": 0, "risk": 0}}
    )
    assert bad.status_code == 422
    bad = client.post("/plans/rank", json={**payload, "weights": {"speed": 1}})
    assert bad.status_code == 422
