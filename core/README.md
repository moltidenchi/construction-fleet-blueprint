# fleetcore

The Python engine behind the construction fleet blueprint: the single source of truth for the worked
examples in `../docs/blueprint.md` and for the data the prototype shows.

| Module | Purpose |
|---|---|
| `j1939` | 29-bit CAN IDs, PGN/SPN decoding with NA/error ranges, DM1 lamps and DTCs, passive TP.BAM/RTS reassembly |
| `obd2` | J1979 mode 01 PIDs, supported-PID discovery, mode 03 DTCs, mode 09 VIN, ISO-TP |
| `hours` | Productive/idle/off/unknown classification with configurable rules and debounce |
| `ledger` | Append-only, hash-chained hours ledger with idempotency and four-eyes adjustments |
| `billing` | Rental rating (caps, minimums, overtime, standby, idle allowance) and supplier invoice reconciliation |
| `alerts`, `catalogue` | Rule engine with hold-for durations, dedup, cooldown, grouping, suppression, escalation, quiet hours, outbox |
| `plans` | Alternative-plan ranking with hard constraints and weighted scoring |
| `examples` | Synthetic data for the worked examples |
| `api` | FastAPI app exposing all of the above (`/docs` for OpenAPI) |

```bash
uv sync --locked
uv run pytest
uv run uvicorn fleetcore.api:app --reload
uv run python scripts/export_demo_data.py   # refresh ../prototype/src/data/core-results.json
```
