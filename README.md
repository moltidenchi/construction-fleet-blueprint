# Construction Fleet Blueprint

A technical blueprint and working proof for a multi-tenant SaaS platform that tracks owned, rented-in
and rented-out construction equipment, and turns machine telemetry into hours, alerts, recovery plans
and evidence-backed invoices.

**Live prototype:** https://moltidenchi.github.io/construction-fleet-blueprint/
**Blueprint:** [`docs/blueprint.md`](docs/blueprint.md) · PDF: [`docs/blueprint.pdf`](docs/blueprint.pdf) · one-page boards: [`docs/boards/`](docs/boards)

> Everything here is synthetic: companies, sites, machines, prices and events. It is a design plus
> working core logic, not a production system, and it describes no real deployment or customer.
> Built by Molti Denchi with AI assistance.

![Live map](docs/screenshots/01-live-map.png)

## What Is Inside

| Part | Path | What it shows |
|---|---|---|
| Blueprint | `docs/blueprint.md` | Architecture, stack, data model, device integration, workflows, billing, alerts, plans, security, scaling, roadmap, effort, risks |
| SQL schema | `docs/sql/schema.sql` | PostGIS + TimescaleDB, row-level security, an immutable hash-chained hours ledger; `test_schema.sql` checks it in CI |
| Python engine | `core/` | `fleetcore`: J1939 and OBD-II decoding, productive/idle classification, hours ledger, rental rating, supplier reconciliation, alert engine, alternative-plan ranking, FastAPI app |
| Prototype | `prototype/` | Vite + TypeScript + MapLibre: live map with clustering, playback and geofences, asset telemetry, alerts inbox, alternative plans, billing with evidence, four role dashboards |

One source of truth: every number in the docs and in the prototype comes from `fleetcore`.
`core/scripts/export_demo_data.py` exports the results the prototype shows, and CI fails if that export is stale.

## Highlights

- **Billing you can audit.** Each invoice line links to ledger entries; the ledger is append-only,
  SHA-256 hash-chained, and corrections need a second approver. Worked example: a week of hire rates to
  €2,729.38, and a supplier's €4,960.00 invoice for the same week is reconciled with €2,230.62 disputed
  and every euro explained.
- **Safe device integration.** Listen-only J1939 decoding (PGNs 61444, 65253, 65262, 65266, 65276, 65265,
  65217, DM1 65226 with transport-protocol reassembly) and OBD-II J1979. Never add termination to a live CAN bus.
- **Alerts that explain themselves.** Each alert carries what happened, an estimated cost and a recommended
  action. Critical alerts need acknowledgment and escalate, High alerts send reminders, Info alerts go to a digest.
- **Explainable recovery plans.** Hard constraints exclude options with a stated reason; the remaining options are ranked on
  cost, time and risk with weights the user can change.
- **Tenant isolation proven in CI**, including a TimescaleDB limitation (no continuous aggregates or
  compression on RLS tables) and the view-based design that works around it.

## Screenshots

| | |
|---|---|
| ![Asset detail](docs/screenshots/02-asset-detail-ex07.png) | ![Route playback](docs/screenshots/03-playback-truck.png) |
| ![Alerts inbox](docs/screenshots/04-alerts-inbox.png) | ![Alternative plans](docs/screenshots/05-alternative-plans.png) |
| ![Customer invoice](docs/screenshots/06-billing-invoice.png) | ![Supplier reconciliation](docs/screenshots/07-supplier-reconciliation.png) |
| ![Fleet manager dashboard](docs/screenshots/08-dashboard-fleet-manager.png) | ![Customer portal](docs/screenshots/11-customer-portal.png) |

## Run It

Requirements: [uv](https://docs.astral.sh/uv/) and Node.js 24.

```bash
# Python engine and API
cd core
uv sync --locked
uv run pytest                                   # 160 tests, about 99 % coverage
uv run ruff check . && uv run ruff format --check .
uv run uvicorn fleetcore.api:app --reload       # OpenAPI docs at http://127.0.0.1:8000/docs

# Prototype
cd ../prototype
npm ci
npm run dev                                     # http://localhost:5173/construction-fleet-blueprint/
npm run typecheck && npm run test:unit
npm run build && npx playwright install chromium && npm run test:e2e

# SQL schema (needs Docker)
docker run -d --name fleet-db -e POSTGRES_PASSWORD=local-only -p 5432:5432 timescale/timescaledb-ha:pg17
PGPASSWORD=local-only psql -h localhost -U postgres -c "CREATE DATABASE fleet"
PGPASSWORD=local-only psql -h localhost -U postgres -d fleet -v ON_ERROR_STOP=1 \
  -f docs/sql/schema.sql -f docs/sql/test_schema.sql
```

Prototype URL options: `?role=dispatcher|finance|customer`, `?freeze` (stop the clock),
`?t=0905` (time of the synthetic day), `?offline` (bundled map style, no tile requests).

Regenerate the documents: `node prototype/scripts/render-docs.mjs` (PDF) and
`node prototype/scripts/render-boards.mjs` (boards), both from the `prototype/` dependencies.

## Licence and Credits

MIT © 2026 Molti Denchi. Map data © OpenStreetMap contributors (ODbL), tiles by OpenFreeMap / OpenMapTiles,
routes computed with OSRM, map rendering by MapLibre GL JS (BSD-3-Clause), Barlow fonts (OFL).
Full list in [`THIRD-PARTY-NOTICES.md`](THIRD-PARTY-NOTICES.md).
