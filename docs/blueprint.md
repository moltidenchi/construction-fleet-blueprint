# Construction Fleet Platform: Technical Blueprint

**Author:** Molti Denchi · **Version:** 1.0.0 · **Licence:** MIT
**Live prototype:** https://moltidenchi.github.io/construction-fleet-blueprint/
**Source:** https://github.com/moltidenchi/construction-fleet-blueprint

This blueprint answers every deliverable in section 16 of the brief. It is a design and a working
proof of the hardest parts, not a finished product. All names, sites, machines, prices and
companies are synthetic. Nothing here describes a real deployment or customer.

Every number in the worked examples below comes from code that runs and is tested:

| Artifact | Where | What it proves |
|---|---|---|
| Python engine `fleetcore` | `core/src/fleetcore` | J1939/OBD-II decoding, productive/idle classification, hash-chained hours ledger, rental rating, supplier reconciliation, alert engine, alternative-plan ranking |
| FastAPI app | `core/src/fleetcore/api.py` | The same logic behind REST + OpenAPI (`/docs`) |
| SQL schema | `docs/sql/schema.sql` | PostGIS + TimescaleDB + row-level security + immutable ledger, checked in CI against a real database (`docs/sql/test_schema.sql`) |
| Web prototype | `prototype/` | Map, playback, alerts, alternative plans, billing evidence, four role dashboards |
| Tests | CI | 160 pytest (99 % coverage), SQL assertions, 3 vitest, 8 Playwright |

## Contents

1. Summary of decisions
2. Architecture
3. Technology stack and justification
4. Data model
5. Device and protocol integration
6. Telemetry processing: engine hours and productive/idle
7. Key workflows
8. Rental and commercial engine with worked examples
9. Alerts: catalogue, rules and escalation
10. Alternative-plan engine
11. Dashboards, web and mobile UI
12. Security and reliability
13. Scaling path
14. Roadmap
15. Effort estimate
16. Technical risks and mitigations

---

## 1. Summary of decisions

- **Start as a modular monolith.** One FastAPI codebase with hard module boundaries (assets, telemetry,
  projects, logistics, rental, alerts, plans, billing). Modules talk through a small in-process
  interface plus events on NATS JetStream. A module becomes a separate service only when a metric demands it.
- **Buy the trackers and run Traccar first.** Commercial CAN/J1939 trackers plus Traccar decode more than
  200 tracker protocols from day one. A Go gateway replaces Traccar per protocol once volume justifies it.
- **One Postgres, three jobs.** PostgreSQL 17 with PostGIS for operations and geography and TimescaleDB
  for telemetry. Redis holds the latest positions; S3 holds photos, signatures and documents.
  ClickHouse comes only when analytics outgrow Timescale continuous aggregates.
- **Billing is derived, never typed.** Hours land in an append-only, hash-chained ledger. Rating turns the
  ledger into invoice lines, and every line carries pointers to the ledger entries and the events behind it.
- **Alerts explain themselves.** Each alert carries what happened, an estimated cost and a recommended action.
  Severity decides the delivery contract: Critical needs acknowledgment and escalates, High sends reminders,
  Info goes into a digest.
- **Recovery plans are explainable.** Version 1 ranks options with hard constraints and a weighted score the
  user can re-weight; prediction models come later, once there is labelled history.
- **AWS, Terraform, containers.** ECS Fargate and managed services first; Kubernetes only when the
  service count and team size justify it.

## 2. Architecture

```mermaid
flowchart LR
  subgraph Field
    T[CAN/J1939 trackers<br/>ignition, I/O, BLE, battery]
    O[OBD-II dongles]
    B[BLE tags on tools<br/>and attachments]
    M[Mobile apps<br/>operators and drivers]
    OEM[OEM telematics<br/>AEMP 2.0 / ISO 15143-3]
  end
  subgraph Ingestion
    TR[Traccar<br/>protocol decoders]
    GW[Go gateways<br/>TCP/UDP/MQTT, later]
    AEMP[AEMP poller]
  end
  subgraph Core["Modular monolith (FastAPI)"]
    API[REST/OpenAPI + WebSocket/SSE]
    MODS[assets · projects · logistics<br/>rental · billing · alerts · plans]
  end
  subgraph Stream["NATS JetStream"]
    RAW[(telemetry.raw)]
    NORM[(telemetry.normalized)]
    EV[(domain events)]
  end
  subgraph Workers
    NM[normaliser + quality flags]
    ES[engine-state + hours ledger]
    GF[geofence + trip + ETA]
    AL[alert engine + outbox]
  end
  subgraph Data
    PG[(PostgreSQL 17<br/>PostGIS + TimescaleDB)]
    RD[(Redis<br/>live positions)]
    S3[(S3<br/>photos, POD, docs)]
  end
  N[Notification providers<br/>push, SMS, email, voice]
  W[Web portals<br/>React + MapLibre]

  T --> TR
  O --> TR
  B --> M
  T -.later.-> GW
  OEM --> AEMP
  TR --> RAW
  GW --> RAW
  AEMP --> RAW
  M --> API
  RAW --> NM --> NORM
  NORM --> ES & GF & AL
  ES --> PG
  GF --> EV
  NM --> RD
  AL --> N
  EV --> MODS
  MODS --> PG
  MODS --> S3
  API --> MODS
  W --> API
```

**Data path for one position report:** the tracker sends a packet to Traccar → a forwarder publishes it to
`telemetry.raw.<tenant>.<device>` → the normaliser applies unit conversion, J1939 NA/error handling and
plausibility checks, then writes Redis (latest position, about 1 ms) and `telemetry.normalized` → workers
update engine state, geofences, trips and alerts → TimescaleDB stores raw and normalised rows, and the
WebSocket gateway fans the update out to subscribed, tenant-scoped clients. The design target is under
2 s p50 from device to screen; the 5 s update target is then set by the tracker's reporting interval.

**Why events plus a monolith:** JetStream gives durable, replayable streams with per-consumer
acknowledgment. Workers can be scaled or rewritten (for example in Go) without touching the business
modules, while the business logic stays in one deployable unit with one database transaction boundary.

**Module boundaries** (to be enforced with import-linter in CI once the modules exist):

| Module | Owns | Publishes |
|---|---|---|
| assets | assets, classes, devices, maintenance, certifications | `asset.status_changed` |
| telemetry | positions, signals, engine-state intervals | `engine.state_changed`, `fault.active` |
| projects | projects, sites, tasks, cost codes, assignments | `assignment.changed` |
| logistics | deliveries, dispatch, proof of delivery | `delivery.*` |
| rental | contracts, rate cards, ledger, rating | `ledger.appended`, `contract.limit_near` |
| billing | invoices, supplier reconciliation, exports, subscriptions | `invoice.issued` |
| alerts | rules, alerts, events, outbox | `alert.raised`, `alert.escalated` |
| plans | incidents, options, decisions | `plan.decided` |

## 3. Technology stack and justification

| Layer | Choice | Why | Alternative |
|---|---|---|---|
| Cloud | AWS (eu-central-1 primary) | Brief preference; managed Postgres, IoT and notification services | GCP: Cloud SQL + Pub/Sub; Azure: Flexible Server + Event Hubs |
| IaC | Terraform + Terragrunt per environment | Reviewable, repeatable environments | Pulumi |
| Compute | ECS Fargate → EKS when more than about 10 services | No cluster to run at the start | Single VM with Docker Compose for pilots |
| Ingestion | Traccar (Apache-2.0) → Go gateways | More than 200 protocols on day one; Go for high fan-in TCP later | EMQX for MQTT-native devices; AWS IoT Core |
| Stream | NATS JetStream → Redpanda/Kafka at scale | One small binary, replay, subjects map onto tenants | Kinesis |
| Backend | Python 3.12, FastAPI, Pydantic v2, SQLAlchemy 2 | Fast iteration on business rules; typed OpenAPI | Django for heavier admin needs |
| Hot path | Go | Low-latency decoders and geofence workers | Rust |
| Operational DB | PostgreSQL 17 + PostGIS | Geofences, routes and spatial joins in SQL | – |
| Telemetry | TimescaleDB hypertables, continuous aggregates, compression | Same SQL and backups; about 10–20× compression | ClickHouse for analytics at large scale |
| Cache/live | Redis (ElastiCache) | Latest position per asset, rate limits, WebSocket fan-out | – |
| Objects | S3 with SSE-KMS and lifecycle rules | Photos, signatures, PDFs | – |
| Maps | MapLibre GL, vector tiles (self-hosted OpenMapTiles or a commercial provider), offline packs | Open source, no per-load fee | Mapbox |
| Routing | Valhalla (truck costing, height/weight limits) + map matching | Truck restrictions, low bridges | OSRM (car), HERE/TomTom for live traffic |
| Web | React + TypeScript, TanStack Query, MapLibre | Brief preference; the prototype shows the map/UI patterns in plain TS | – |
| Mobile | Kotlin (Android) + Swift (iOS) for background location/BLE; shared Kotlin Multiplatform sync core | Background location and BLE are where cross-platform frameworks break | React Native with native modules |
| Offline sync | SQLite on device + operation log with per-field version vectors | Conflict-aware sync | PowerSync, ElectricSQL |
| Auth | OIDC (Cognito or Keycloak), SAML for enterprise | SSO, MFA, scoped API keys | Auth0 |
| Observability | OpenTelemetry → Grafana (Prometheus, Loki, Tempo) | One view for traces, logs and metrics | Datadog |

## 4. Data model

The full DDL is in [`docs/sql/schema.sql`](sql/schema.sql). It runs in CI on
`timescale/timescaledb-ha:pg17`, and [`docs/sql/test_schema.sql`](sql/test_schema.sql) asserts tenant
isolation, customer scoping, ledger immutability, the four-eyes rule, hash-chain verification and PostGIS geofencing.

```mermaid
erDiagram
  TENANT ||--o{ CUSTOMER : has
  TENANT ||--o{ ASSET : owns
  TENANT ||--o{ PROJECT : runs
  ASSET_CLASS ||--o{ ASSET : types
  ASSET ||--o{ DEVICE : "fitted with"
  ASSET ||--o{ ASSIGNMENT : "assigned via"
  PROJECT ||--o{ SITE : contains
  PROJECT ||--o{ COST_CODE : "budgets by"
  SITE ||--o{ ASSIGNMENT : "hosts"
  OPERATOR ||--o{ ASSIGNMENT : drives
  OPERATOR ||--o{ CERTIFICATION : holds
  ASSET ||--o{ MAINTENANCE_WINDOW : "serviced in"
  ASSET ||--o{ POSITION : "reports (hypertable)"
  ASSET ||--o{ SIGNAL : "reports (hypertable)"
  ASSET ||--o{ ENGINE_STATE_INTERVAL : "derived (hypertable)"
  ASSET ||--o{ HOURS_LEDGER : "usage facts"
  RENTAL_CONTRACT ||--o{ HOURS_LEDGER : rates
  CUSTOMER ||--o{ RENTAL_CONTRACT : signs
  RENTAL_CONTRACT ||--o{ INVOICE : bills
  INVOICE ||--o{ INVOICE_LINE : contains
  INVOICE_LINE ||--o{ INVOICE_LINE_EVIDENCE : "proved by"
  HOURS_LEDGER ||--o{ INVOICE_LINE_EVIDENCE : cited
  RENTAL_CONTRACT ||--o{ SUPPLIER_INVOICE_LINE : "reconciled"
  CUSTOMER ||--o{ DELIVERY : receives
  DELIVERY ||--o{ PROOF_OF_DELIVERY : "proved by"
  ALERT_RULE ||--o{ ALERT : raises
  ALERT ||--o{ ALERT_EVENT : "audit trail"
  ALERT ||--o{ NOTIFICATION_OUTBOX : delivers
```

### 4.1 Tenant isolation: two layers

1. **Row-level security on every tenant table.** Each request sets `app.tenant_id` (and
   `app.customer_id` for portal users) with `SET LOCAL` inside its transaction. Two policies apply: a
   *restrictive* policy `tenant_id = app.current_tenant()` and a permissive `USING (true)`, so any future
   permissive policy can never widen access beyond the tenant. `FORCE ROW LEVEL SECURITY` makes the policy
   bind the table owner too. A separate `customer_scope` restrictive policy limits portal users to their own
   contracts, deliveries and invoices.
2. **Least-privilege roles.** `fleet_app` (the API) has no DDL rights and cannot `UPDATE`/`DELETE` the ledger
   or alert history. `fleet_ingest` (workers) can write telemetry but cannot read invoices. Migrations run
   as a third, owner role.

**A TimescaleDB constraint found while building this:** TimescaleDB refuses continuous aggregates
and columnstore compression on hypertables that have RLS enabled. The design therefore keeps telemetry
hypertables (`position`, `signal`, `engine_state_interval`) *without* RLS, gives `fleet_app` **no grants
on them**, and exposes them only through `security_barrier` views (`position_v`, `signal_v`,
`daily_engine_hours_v`) that filter by `app.current_tenant()`. The CI test proves the app role
can read only its own tenant's telemetry through the views and gets "permission denied" on the base tables.

### 4.2 The immutable hours ledger

```sql
CREATE TABLE app.hours_ledger (
  tenant_id     uuid NOT NULL,
  seq           bigint NOT NULL,               -- gap-free per tenant, assigned by trigger
  entry_id      uuid PRIMARY KEY,
  asset_id      uuid NOT NULL,
  contract_id   uuid,
  kind          text NOT NULL CHECK (kind IN ('usage','adjustment','reversal')),
  period        tstzrange NOT NULL,
  productive_h  numeric(8,3) NOT NULL,
  idle_h        numeric(8,3) NOT NULL,
  day_status    text NOT NULL,                 -- working | standby | breakdown | weekend ...
  source        text NOT NULL,                 -- e.g. 'J1939 PGN 65253 + classifier rules v3'
  meter_start_h numeric(12,2), meter_end_h numeric(12,2),
  idempotency_key text NOT NULL,
  adjusts_entry uuid REFERENCES app.hours_ledger(entry_id),
  reason        text,
  created_by    uuid NOT NULL,
  approved_by   uuid,                          -- four-eyes: must differ from created_by
  prev_hash     bytea NOT NULL,
  entry_hash    bytea NOT NULL,                -- sha256(prev_hash || canonical payload)
  UNIQUE (tenant_id, seq), UNIQUE (tenant_id, idempotency_key),
  EXCLUDE USING gist (tenant_id WITH =, asset_id WITH =, period WITH &&) WHERE (kind = 'usage')
);
```

- A `BEFORE INSERT` trigger takes a per-tenant advisory lock, assigns the next `seq`, and computes
  `entry_hash = sha256(prev_hash || payload)`. Timestamps in the payload are epoch numbers, so the hash does not
  depend on the session's `TimeZone` (the CI test verifies the chain under `America/Santiago`).
- `UPDATE`, `DELETE` and `TRUNCATE` are rejected by triggers, even for the owner.
- Corrections are new `adjustment` or `reversal` rows that reference the original, carry a reason and
  need a second approver. `app.effective_usage` folds adjustments into the current view.
- `app.verify_ledger(tenant)` recomputes the chain and returns the first broken `seq`. It runs nightly and
  before every invoice run; the head hash is also written to the invoice so a customer can verify it later.

## 5. Device and protocol integration

### 5.1 Hardware strategy

Buy, configure, and defer custom hardware:

| Asset type | Device | Data |
|---|---|---|
| Heavy plant with J1939 (excavators, dozers, loaders, cranes, trucks) | CAN tracker with contactless CAN reader or a deutsch-9 Y-cable, ignition, 2 analog + 2 digital inputs, BLE, backup battery, 4G/LTE-M | J1939 PGNs, DM1 faults, operator iButton/RFID, PTO input |
| Cars, pickups | OBD-II tracker (ISO 15765-4) | J1979 PIDs, VIN, DTCs |
| Older or non-CAN plant, generators, light towers | Tracker with ignition and engine-run input (alternator W/D+), fuel sender on analog input | Hours from the run signal |
| Trailers, attachments, containers | Battery tracker (multi-year, 1–4 reports/day, movement wake) | Position, movement |
| Portable tools, buckets, breakers | BLE tags, detected by trackers on nearby machines and by the mobile app | Presence and "companion missing" alerts |
| OEM-connected machines | AEMP 2.0 / ISO 15143-3 API polling | Hours, location, fuel, faults, without hardware |

**Installation rules** (in the installer app checklist):

- Read-only connection: contactless inductive CAN readers wherever possible. When a direct tap is
  used, the device's CAN controller runs in **listen-only mode** and sends no frames, not even ACKs.
- **Never add termination to a live CAN bus.** The bus already has two 120 Ω terminators; a third one
  drops the resistance to 40 Ω and can take machine ECUs offline. The installer app measures and
  records the CAN-H/CAN-L resistance (expected ~60 Ω with the machine off) before and after installation.
- Fused supply, reverse-polarity and load-dump protection (ISO 7637-2), IP67 enclosures, tamper input.
- Deep sleep with movement or ignition wake, so the device never drains the machine battery; backup battery
  for power-cut alerts.
- Low polling: OBD requests at most once per 10 s per PID; J1939 is broadcast, so no requests are needed for
  core PGNs. Request PGN 59904 for engine hours only when the PGN is not broadcast, and at most hourly.

### 5.2 J1939 decoding (implemented in `fleetcore.j1939`)

29-bit identifier: `priority (3) | reserved/EDP (1) | data page (1) | PF (8) | PS (8) | source address (8)`.
If PF < 240 (PDU1), PS is a destination address and is not part of the PGN; if PF ≥ 240 (PDU2), PS is a
group extension and is part of the PGN.

| PGN | Name | SPNs decoded | Scaling |
|---|---|---|---|
| 61444 | EEC1 | 190 engine speed, 512/513 torque | 0.125 rpm/bit; 1 %/bit −125 |
| 65253 | HOURS | 247 total engine hours, 249 revolutions | 0.05 h/bit; 1000 r/bit |
| 65262 | ET1 | 110 coolant, 174 fuel, 175 oil temp | 1 °C −40; 0.03125 °C −273 |
| 65266 | LFE | 183 fuel rate, 184 economy, 51 throttle | 0.05 L/h; 1/512 km/L; 0.4 % |
| 65276 | DD | 96 fuel level | 0.4 %/bit |
| 65265 | CCVS | 84 wheel-based speed | 1/256 km/h |
| 65217 | VDHR | 917 high-res total distance | 5 m/bit |
| 65226 | DM1 | lamps (MIL, red stop, amber, protect) + DTC list | SPN 19 bits, FMI 5, CM, OC 7 |

**Value status** follows J1939-71: for 1 byte, 0xFB and below is valid, 0xFE is error, 0xFF is not available.
2- and 4-byte parameters use the matching ranges. Error and NA values are stored with a quality flag
and **never** enter calculations. Values above the documented range are flagged `out_of_range`.

**Multi-packet messages:** DM1 with more than one DTC arrives over the transport protocol (TP.BAM, PGN
60416/60160). `TransportReassembler` reassembles BAM and observes RTS/CTS sessions *passively*
(it never sends CTS or ACK), validates size against packet count, honours aborts and discards sessions
with invalid sequence numbers. The production gateway adds the J1939-21 T1 (750 ms) session timeout.

**Manufacturer-specific signals:** proprietary PGNs (61184 PropA, 65280–65535 PropB) are decoded by
per-make/model JSON definitions that the support team can version without a deploy. Unknown PGNs are kept raw.

### 5.3 OBD-II (implemented in `fleetcore.obd2`)

- ISO 15765-4 CAN (11/29-bit, 250/500 kbit/s), ISO-TP single, first and consecutive frame reassembly.
  Legacy K-line/J1850 is handled by tracker firmware and arrives already decoded.
- Mode 01 supported-PID discovery (PIDs 00/20/40/... bitmaps), so only supported PIDs are polled.
- Decoded PIDs: 04 engine load, 05 coolant, 0C RPM, 0D speed, 1F runtime, 2F fuel level, 42 module voltage,
  5E fuel rate. Mode 03 DTCs (P/C/B/U), mode 09 PID 02 VIN.

### 5.4 AEMP 2.0 / ISO 15143-3

A poller per OEM account pulls the fleet snapshot and time-series endpoints (cumulative operating hours,
location, fuel used, fault codes) at the provider's allowed rate. It publishes into `telemetry.raw` with
`source='aemp:<oem>'` so the rest of the pipeline treats it like any other device. Where an asset has both an
OEM feed and a tracker, the tracker is the primary source and the OEM hours are a cross-check.

### 5.5 Normalised telemetry record

```json
{"tenant":"t-1","asset":"EX-07","device":"dev-112","ts":"2026-03-09T09:41:55Z",
 "received":"2026-03-09T09:41:57Z","signal":"engine_coolant_temp","value":108,"unit":"degC",
 "source":"j1939:65262:spn110:sa0","quality":"ok","raw":"9C"}
```

`ts` is the device time, `received` the server time. A gap of more than 120 s between them flags `late`;
device clock drift of more than 5 min flags `clock_suspect`, and the server time is used for ordering.

## 6. Engine hours and productive/idle classification

Implemented in `fleetcore.hours`; the rules are per asset class and editable by tenant admins.

| State | Default rule |
|---|---|
| off | ignition off, or RPM = 0 |
| idle | ignition on, RPM ≥ 400, engine load < 30 %, speed < 3 km/h |
| productive | load ≥ 30 % (or the PTO/work input is active), or travelling ≥ 3 km/h when travel counts |
| unknown | gap > 300 s between samples, or the sample is invalid |

States shorter than 60 s merge into their neighbour (debounce). Hours from the classifier are reconciled
daily against the engine hour meter (SPN 247). If they differ by more than 5 %, the day goes to review instead of
straight to the ledger. Idle cost = idle hours × the asset's idle rate (fuel burned at idle × fuel
price, plus wear and operator time). In the prototype, EX-07 is configured at €38/h.

## 7. Key workflows

### 7.1 Breakdown to recovery decision

```mermaid
sequenceDiagram
  participant ECU as Excavator ECU
  participant TRK as Tracker
  participant PIPE as Pipeline
  participant AL as Alert engine
  participant SUP as Site supervisor
  participant PL as Plan engine
  participant FM as Fleet manager
  ECU->>TRK: DM1 SPN 110 FMI 0 + red stop lamp
  TRK->>PIPE: CAN frames (listen-only)
  PIPE->>AL: fault.active, coolant 108 °C for 2 min
  AL->>SUP: Critical alert (push + SMS), cost €2,500, "stop engine"
  Note over AL,SUP: No ack in 5 min → fleet manager, 15 min → director
  SUP->>AL: Acknowledge
  AL->>PL: incident: task T-4471 at risk
  PL->>FM: 4 ranked options + 2 excluded with reasons
  FM->>PL: Select "own EX-11 from depot"
  PL-->>FM: lowbed TR-40 booked, crew and customer notified, schedule revised
```

### 7.2 Other core workflows

| Workflow | Steps |
|---|---|
| Device onboarding | Scan the tracker QR code → claim it under the tenant (one-time code; the device certificate comes from the per-tenant CA) → choose a profile (J1939 heavy, OBD light, battery) → installer checklist with bus resistance and photos → 10-minute live check (PGNs seen, GPS fix, ignition) → active |
| Hire out (rented-out) | Quote → contract with rate card and limits → delivery with POD → daily ledger entries from telemetry → weekly draft invoice → approval → export to accounting (CSV, DATEV, Xero/QuickBooks API) |
| Rent in | PO and contract → machine fitted with a battery or OBD tracker on arrival → usage tracked like own fleet → supplier invoice imported (CSV/PDF parsed) → automatic reconciliation → dispute pack |
| Delivery | Dispatcher assigns truck and driver → driver app: start, live ETA, route deviation → arrival geofence → quantity check → photo + signature or rejection with reason → customer sees it in the portal |
| Transfer between sites | Request → plan engine checks availability and trailer compatibility → lowbed booked → departure/arrival geofence events close the old assignment and open the new one |
| Ledger adjustment | Finance proposes an adjustment with a reason → a second person approves → new entry chained; the old entry is unchanged |
| Maintenance | Service due from hours/calendar → work order → maintenance window suppresses alerts and blocks assignment → inspection checklist in the mobile app → close |

## 8. Rental and commercial engine

### 8.1 Rate card and rules (implemented in `fleetcore.billing.rate_rental`)

All money is `Decimal`, rounded half-up to cents per line. Inputs are the effective ledger entries for the period.

Synthetic rate card for a 20 t excavator (contract RC-1180):

| Rule | Value |
|---|---|
| Hourly rate | €95.00 |
| Daily cap | €620.00 (reached at 6.53 h) |
| Weekly cap | €2,480.00 |
| 28-day cap | €7,440.00 |
| Minimum billable hours on a working day | 4 h |
| Overtime | hours above 8/day at ×1.5 = €142.50/h, outside the day cap |
| Standby (machine on site, not allowed to work, e.g. wind) | 50 % of the day cap |
| Idle allowance | idle billable up to 25 % of productive hours |
| Unused weekend days | free |
| Breakdown days | not chargeable |
| Contract limit | warn at 90 % of hours or value limits |

### 8.2 Worked example: one week of hire (exact numbers from the tests)

| # | Day | Ledger evidence | Rating | Amount |
|---|---|---|---|---|
| 1 | Mon 2 Mar | L000101: 7.0 h productive + 3.0 h idle; idle allowance 1.75 h → 8.75 h billable | 8 h × €95 = €760 → day cap | €620.00 |
| 2 | Mon 2 Mar | L000101 | overtime 0.75 h × €142.50 | €106.88 |
| 3 | Tue 3 Mar | L000102: 6.0 h + 1.0 h idle = 7.0 h | 7 h × €95 = €665 → day cap | €620.00 |
| 4 | Wed 4 Mar | L000103: standby + weather event (wind gusts 17 m/s) | 50 % × €620 | €310.00 |
| 5 | Thu 5 Mar | L000104: 2.0 h + 0.5 h idle = 2.5 h | minimum 4 h × €95 | €380.00 |
| 6 | Fri 6 Mar | L000105: 8.0 h + 1.0 h idle = 9.0 h | 8 h → day cap €620 | €620.00 |
| 7 | Fri 6 Mar | L000105 | overtime 1 h × €142.50 | €142.50 |
| – | Sat 7 / Sun 8 | L000106, L000107: no engine hours | unused weekend | €0.00 |
| 8 | Mon 9 Mar | L000108 + DM1 SPN 110 FMI 0 | breakdown, not chargeable | €0.00 |
| 9 | week 1 | sum of lines 1, 3, 4, 5, 6 = €2,550 | weekly cap €2,480 | −€70.00 |
| | **Total** | **28.75 billable hours** | | **€2,729.38** |

Overtime sits outside the weekly cap, as is common in plant-hire terms; the cap is a configurable
per-contract flag. Every line carries its evidence IDs, and the invoice header carries the ledger head hash.

### 8.3 Worked example: supplier invoice reconciliation (rented-in EX-12)

The supplier billed the same machine-week, under the same contract, at **€4,960.00**. Rating our own
ledger gives **€2,729.38**. The **€2,230.62** gap is fully explained, with one finding per line plus the cap:

| Supplier line | Finding | Disputed |
|---|---|---|
| S-102 overtime 2 h × €142.50 | Hours above telemetry: ledger supports 0.75 h | €178.12 |
| S-103 base 7 h × €95 = €665 | Daily cap not applied | €45.00 |
| S-104 base 8 h on Wed | Standby billed as working (contract says €310) | €310.00 |
| S-107 overtime at €150 | Rate differs from contract (€142.50) | €7.50 |
| S-108 Sat 7 Mar base 8 h | No usage recorded: telemetry shows 0 engine hours | €620.00 |
| S-109 Mon 9 Mar base 8 h | Billed on a non-chargeable (breakdown) day | €620.00 |
| S-110 Thu 5 Mar base 4 h | Duplicate line: second base line for the same day | €380.00 |
| (period) | Weekly cap not applied | €70.00 |
| | **Total disputed** | **€2,230.62** |

"Export Dispute" produces a CSV and PDF with the ledger entries and hashes for each finding.

### 8.4 Platform subscription billing

| Plan | Price (indicative) | Included |
|---|---|---|
| Starter | €4 per tracked asset per month, minimum 10 | Tracking, hours, basic alerts, 1 year of history |
| Professional | €9 per asset per month | Projects, rental billing, logistics, all alerts, plans, API |
| Enterprise | Custom | SSO/SAML, dedicated database option, 7-year retention, SLA |

Usage charges: SMS and voice escalations at cost + 20 %, AEMP connectors per OEM account. Plan limits
(assets, users, API calls) are checked at write time and raise `subscription_limit` alerts at 90 %.
Billing runs through Stripe Billing (metered usage records). Payment failures follow the dunning flow and
raise `payment_failed`; the tenant drops to read-only after 21 days, and tracking data keeps flowing.

### 8.5 Internal chargebacks and profitability

Each ledger entry inherits the project and cost code from the assignment active during its period
(the `assignment` table has an exclusion constraint so assignments cannot overlap). Chargeback = productive hours ×
internal rate + idle hours × idle rate + transport + fuel. The finance dashboard compares chargeback
revenue with operating cost (depreciation, maintenance, fuel, insurance) per asset and per project.

## 9. Alerts

### 9.1 Every alert answers three questions

Illustrative payload:

```json
{"rule":"engine_overheat","severity":"critical","asset":"EX-07",
 "what":"Coolant 108 °C for 2 min (limit 105 °C), DM1 SPN 110 FMI 0",
 "cost":{"estimate_eur":2500,"basis":"expected downtime 8 h × €312.50/h downtime cost"},
 "action":"Stop the engine now, let it idle-cool, check coolant level and the fan belt",
 "evidence":["signal:65262/110@09:41:55Z","dm1:SPN110-FMI0"]}
```

### 9.2 Catalogue (coverage of the brief)

| Group | Alerts | Typical source | Default severity |
|---|---|---|---|
| Health and safety | active faults (DM1/DTC), red stop/amber lamp, overheating, low oil pressure, abnormal coolant, low battery/fuel/DEF, service upcoming/overdue, failed inspection, reported defect, harsh braking, impact, rollover, speeding, seatbelt, expiring certifications | J1939/OBD, accelerometer, app, calendar | Critical: rollover, impact, red lamp, oil pressure; High: overheat, overdue service; Info: upcoming service |
| Security | unauthorised movement, outside approved hours, geofence violation, stationary fuel loss, tracker power cut, GNSS jamming, SIM removal, tamper, operation without an operator | GPS, ignition, fuel sender, tracker events, RFID | Critical/High |
| Operations | late or missing arrival, predicted delay, excessive idle with hourly cost, concrete discharge deadline (90 min from batching), weather lifting limit, missing attachment/companion (BLE), route deviation, restricted road, low bridge | ETA engine, weather API, BLE, routing | High/Info |
| Delivery | dispatched, quantity discrepancy, revised ETA, arrived, POD captured, rejected | Logistics module | Info, High for rejection |
| Commercial | approaching rental cap, overdue return, idle rented-in machine, invoice discrepancy, unauthorised rental use, subscription limit, payment failure, dispute | Ledger, contracts, billing | High/Info |
| Device health | tracker offline, low backup battery, no GNSS, missing CAN data, data allowance, failed firmware update, stale telemetry | Heartbeat checker, device events | High/Info |

Nine rules ship as code-defined defaults in `fleetcore.catalogue` (overheat, low oil pressure,
red stop lamp, excessive idle, after-hours movement, stationary fuel loss, tracker offline, idle rented-in,
rental cap near). The rest are configured through the same no-code rule model.

### 9.3 Rule model (no-code)

```yaml
rule: excessive_idle
event: engine_state            # telemetry | position | fuel | engine_state | heartbeat | daily_utilisation | ...
when:                          # all conditions must hold
  - idle_min >= 20
for: 0s                        # hold-for duration before firing (debounce)
scope: { asset_classes: [excavator, loader], projects: [P-12] }
schedule: { days: Mon-Fri, from: "06:00", to: "18:00", tz: Europe/Budapest }
severity: high
notify: [operator, site_supervisor]
cooldown: 60m                  # same rule and asset: no new alert within the cooldown
group_by: [project]            # one grouped notification per project per window
suppress_in_maintenance: true
cost: { quantity: idle_h, rate: idle_cost_per_h }
action: "Shut down when waiting more than 5 minutes; check the truck cycle"
```

### 9.4 Lifecycle and escalation (implemented in `fleetcore.alerts.AlertEngine`)

```mermaid
stateDiagram-v2
  [*] --> open
  open --> acknowledged: ack
  open --> escalated: no ack in step time (critical)
  escalated --> acknowledged: ack
  acknowledged --> snoozed: snooze (critical needs ack first)
  open --> snoozed: snooze (high/info)
  snoozed --> open: snooze expires, escalation restarts
  acknowledged --> resolved: resolve with comment
  open --> resolved: condition cleared (auto)
  resolved --> [*]
```

| Severity | Delivery contract |
|---|---|
| Critical | Push + SMS immediately, ignores quiet hours. Must be acknowledged. Escalation chain: site supervisor (0 min) → fleet manager (5 min) → operations director (15 min), voice call at the last step |
| High | Push immediately, reminder every 30 min until acknowledged; respects quiet hours (queued until they end) |
| Info | No push; included in the daily digest at 07:00 local time |

Engine features covered by tests: deduplication on (rule, asset) while an alert is active, cooldown,
grouping, maintenance suppression, snooze, acknowledgment, assignment, comments, resolution, an
append-only audit trail, offline heartbeat detection, per-user language with fallback to English,
per-user time zone and quiet hours.

### 9.5 Delivery reliability: target p95 ≤ 60 s

- The alert and its outbox rows are written in **one transaction** (transactional outbox). A dispatcher
  sends outbox rows with an idempotency key `alert_id:step:channel:recipient`, so retries never cause
  double sends.
- Retries with exponential backoff (1 s, 4 s, 15 s, 60 s), then fallback to the next channel (push → SMS → voice).
- Provider receipts (APNs/FCM delivery, Twilio/SNS status callbacks) update the outbox row. Undelivered
  Critical alerts after 60 s trigger the fallback channel.
- Messages that fail permanently go to a dead-letter stream with an on-call alarm (monitored failed-event queue).
- SLO metric: `alert_delivery_seconds` histogram from condition-true to provider-accepted, per severity.

## 10. Alternative-plan engine

### 10.1 Version 1: rules and weighted scoring (implemented in `fleetcore.plans`)

1. **Generate candidates:** own machines of a compatible class (from the class compatibility table),
   rental vendors with stock (vendor API or a stock table), repair-and-wait, reschedule tasks, operator
   reassignment, delivery transfers.
2. **Hard constraints exclude, with a reason shown:** class or capacity below the task need, service due
   before the job ends, committed to a higher-priority project, no certified operator, no truck-compatible
   route (height/weight).
3. **Compute for each option:** time to resume (road ETA from Valhalla truck routing + loading time),
   direct cost (transport + hire or the own machine's rate), idle crew cost (crew €/h × delay),
   **penalty exposure** (liquidated damages for delay beyond the schedule float), and a risk score
   (vendor reliability, machine age, fault history).
4. **Score:** min-max normalise cost, delay and risk across the feasible options, then
   `score = 1 − Σ wᵢ·normᵢ`. The default weights are cost 45 / time 35 / risk 20, and the user can change them
   on screen; the prototype's TypeScript ranker is unit-tested to match the Python one exactly.

### 10.2 Worked example: EX-07 breaks down at Riverside Trench

Task T-4471 needs a ≥ 20 t crawler excavator for 24 machine hours. Crew waiting costs €210/h. The schedule
float is 8 h, then liquidated damages of €3,000/day apply.

| Rank | Option | Resume in | Direct | Idle crew | Penalty | Total | Score |
|---|---|---|---|---|---|---|---|
| 1 | Own EX-11 (23 t) from depot, 17.5 km | 1.9 h | €2,082 | €397 | €0 | **€2,479** | **0.99** |
| 2 | Vendor A 22 t, delivered | 4.4 h | €2,300 | €922 | €0 | €3,222 | 0.90 |
| 3 | Vendor B 25 t, next morning | 16.8 h | €2,190 | €3,521 | €1,096 | €6,806 | 0.57 |
| 4 | Field repair of EX-07 | 30.0 h | €2,220 | €6,300 | €2,750 | €11,270 | 0.12 |
| – | Own EX-03 (21 t) | excluded: service due in 12 h, job needs 24 h | | | | | |
| – | Own WX-02 wheeled (18 t) | excluded: capacity 18 t below the required 20 t | | | | | |

Selecting an option records the decision (who, when, weights, scores) and creates the revised operational
updates: the transfer job for lowbed TR-40, crew notification, customer ETA update, and a revised task schedule.

### 10.3 Later: prediction

With 6–12 months of labelled history: failure risk per asset from fault codes, coolant/oil trends and
hours since service (gradient-boosted trees, SHAP explanations shown next to each prediction); delay
prediction from dwell history; rental overrun forecasting from burn rate against contract limits.
Predictions feed into the same score as extra risk terms, so the ranking stays explainable.

## 11. Dashboards, web and mobile UI

The live prototype demonstrates the following:

| Screen | Prototype | Shows |
|---|---|---|
| Live map | `#/map` | Clustering, status colours, filters (project, class, status), search, sites as geofences, truck routes, offline fallback |
| Route playback | `#/map?asset=TR-14` | Timeline scrubbing, 1–20 min/s speeds, trail, geofence arrivals/departures |
| Asset detail | side panel | Telemetry tiles, productive/idle hours bar, idle cost, hour meter (SPN 247), coolant sparkline with threshold, day timeline, fault |
| Alerts inbox | `#/alerts` | Severity filters, cost and recommended action per alert, ack/snooze/escalate/assign/comment/resolve, audit history |
| Alternative plans | `#/plans` | Live re-weighting, cost mix, exclusions with reasons, decision record |
| Billing | `#/billing` | Invoice with evidence chips → ledger entry with hashes, CSV export; supplier reconciliation and dispute export |
| Dashboards | `#/dashboard` | Fleet manager, dispatcher, finance and customer views (role switch in the top bar) |

Production additions: operator and administrator dashboards, historical trends with date ranges, saved
filters, scheduled report exports (CSV/XLSX/PDF), and white-label customer portals.

**Mobile apps** (Kotlin/Swift): driver and operator mode (assignments, pre-start inspections, defect
photos, delivery POD with signature, offline capture), background location with an adaptive interval, BLE
scanning for tools and attachments, push alerts with acknowledge actions. Offline sync uses an operation log; conflicts are
resolved per field (last writer wins for notes, server wins for status, and both versions kept for
inspection answers). Every write carries a client UUID, so retries are idempotent.

**Design principles:** high contrast for outdoor use, large touch targets (≥ 44 px), a single hi-vis amber
accent for "act now", colour plus text label for every status (never colour alone), and keyboard-accessible controls.

## 12. Security and reliability

| Area | Control |
|---|---|
| Tenant isolation | RLS (restrictive policies, FORCE) + view-only telemetry access + per-request `SET LOCAL`; automated cross-tenant tests in CI |
| Access control | RBAC roles (admin, fleet manager, dispatcher, operator, finance, customer) plus ABAC attributes (project, site, customer) evaluated in the API and mirrored in RLS |
| Authentication | OIDC with MFA; SAML for enterprise; short-lived JWTs (15 min) + rotating refresh tokens |
| Scoped credentials | Per-integration API keys with scopes, expiry and IP allow-lists; stored hashed |
| Device provisioning | Per-tenant CA; devices claimed with a one-time code; mutual TLS where the tracker supports it; for legacy protocols, IMEI allow-lists + network-level isolation (private APN) |
| Encryption | TLS 1.2+ everywhere; RDS, S3 and EBS encrypted with KMS; field-level encryption for operator identity data |
| Audit | Append-only alert events, ledger, and an audit log of administrative actions with actor, time, IP |
| Rate limits | Per tenant and per key token buckets in Redis; ingestion back-pressure through JetStream |
| Idempotency | `Idempotency-Key` header on all POSTs; ledger idempotency keys; outbox keys |
| Backups and recovery | Point-in-time recovery (35 days), daily snapshots copied to a second region; RPO 5 min, RTO 1 h; quarterly restore drills |
| Retention | Raw telemetry 90 days at full resolution, aggregates 7 years; ledger and invoices 10 years (accounting law); configurable per tenant |
| Privacy (GDPR) | Operator tracking only during working time or assignments; data processing agreements; data export and erasure (the ledger keeps a pseudonymous operator ID) |
| Supply chain | Pinned dependencies with lockfiles, Dependabot, container image scanning, signed images |

## 13. Scaling path

Assumptions for sizing: 5 s updates while moving, 60 s while parked or idle, about 300 bytes per normalised message.

| Stage | Assets | Peak msgs/s | Shape |
|---|---|---|---|
| Pilot | < 500 | < 100 | One VM or small ECS service, RDS db.t4g.large, single-node NATS, Traccar on one instance |
| Growth | 5,000 | ~1,000 | ECS services per worker type, RDS r7g.xlarge + read replica, 3-node NATS cluster, Traccar ×2 behind an NLB |
| Scale | 50,000 | ~10,000 | Go gateways replace Traccar for top protocols, Redpanda, TimescaleDB multi-node or tenant sharding, ClickHouse for analytics, EKS |

- **Telemetry volume:** 5,000 assets × an average of 1 msg/12 s × 8 signals ≈ 290 million rows/month;
  compression (about 15× on segment-by asset) keeps it manageable on one large node.
- **Hot spots:** WebSocket fan-out uses Redis pub/sub per tenant channel; geofence checks use an
  in-memory R-tree per tenant, refreshed on geofence change.
- **Splitting the monolith:** split ingestion workers first (already separate processes), then alerts
  (latency SLO), then billing (batch load). Business modules stay together until a team owns each one.
- **Noisy neighbours:** per-tenant JetStream consumer limits; very large tenants can get dedicated workers or a dedicated database.

## 14. Roadmap

```mermaid
gantt
  dateFormat  YYYY-MM-DD
  axisFormat  %b
  section Phase 1 (MVP)
  Foundations, auth, tenancy, CI/CD         :p1a, 2027-01-04, 4w
  Traccar ingestion, normaliser, live map  :p1b, after p1a, 5w
  J1939/OBD decoding, engine hours          :p1c, after p1a, 6w
  Assets, projects, assignments, dashboards :p1d, after p1c, 10w
  Pilot with 1–2 contractors                :milestone, after p1d, 0d
  section Phase 2
  Hours ledger and rental billing           :p2a, after p1d, 6w
  Alerts engine and notifications           :p2b, after p1d, 6w
  Logistics and mobile apps                 :p2c, after p1d, 8w
  Maintenance, alternative plans            :p2d, after p2c, 8w
  section Phase 3
  Predictive models, optimisation           :p3a, after p2d, 8w
  OEM/AEMP connectors, sensors, video-ready :p3b, after p2d, 16w
```

| Phase | Scope | Exit criteria |
|---|---|---|
| 1 (≈ 20 weeks) | Tracking, assets, device integration, engine hours, projects, dashboards | 200 machines live in a pilot; hours within 2 % of the hour meter; map updates under 5 s p95 |
| 2 (≈ 16 weeks) | Rental billing and ledger, logistics with POD, maintenance, alerts with escalation, alternative plans, mobile apps | First invoices rated from the ledger; Critical alert delivery p95 ≤ 60 s; supplier reconciliation in use |
| 3 (≈ 16 weeks) | Predictive analytics, route and fleet optimisation, AEMP/OEM integrations, sensors (load cells, tilt), video readiness (event clips to S3) | Prediction precision targets agreed with pilot customers |

## 15. Effort estimate

Team: tech lead/architect, 2 backend (Python/Go), 1 web, 1 mobile, 0.5 DevOps, 0.5 QA, 0.5 product
design, plus a part-time hardware/installation specialist during Phase 1.

| Workstream | Phase 1 | Phase 2 | Phase 3 |
|---|---|---|---|
| Platform (tenancy, auth, CI/CD, IaC, observability) | 14 | 6 | 4 |
| Ingestion and decoding (Traccar, normaliser, J1939/OBD, AEMP) | 16 | 4 | 10 |
| Telemetry processing (engine state, hours, geofences, ETA) | 14 | 6 | 6 |
| Business modules (assets, projects, logistics, rental, billing) | 18 | 26 | 6 |
| Alerts and notifications | 4 | 14 | 4 |
| Alternative plans and predictions | – | 8 | 16 |
| Web portals | 18 | 16 | 8 |
| Mobile apps | 6 | 20 | 8 |
| QA, security, docs | 10 | 10 | 8 |
| **Person-weeks** | **100** | **110** | **70** |

**Total ≈ 280 person-weeks (about 13 months with the team above), ±25 %.** Indicative cloud
cost for the growth stage (5,000 assets): about €3,500–5,000/month, dominated by RDS, NAT/data transfer and
SMS/voice escalations.

## 16. Technical risks and mitigations

| Risk | Impact | Mitigation |
|---|---|---|
| Machines broadcast different or proprietary PGNs, or none on the diagnostic port | Missing hours or faults | Per-model decoder definitions as data; AEMP feeds; ignition/alternator run-input fallback; installer checklist verifies the PGNs seen |
| CAN installation damages machines or voids warranties | Safety and legal exposure | Contactless readers, listen-only mode, never add termination, recorded bus resistance, certified installers |
| Classifier hours disagree with the hour meter or with operator records | Billing disputes | Daily meter reconciliation, review queue above 5 %, adjustments with four-eyes approval, evidence on every line |
| Customers or suppliers reject telemetry-based billing | Commercial | Contract clause naming the ledger as the record; customer portal with the same evidence; hash-chain verification |
| TimescaleDB features conflict with RLS (found during this work) | Tenant leak or no compression | No RLS on telemetry; no grants on base tables; `security_barrier` views; CI test proves isolation |
| Alert fatigue | Ignored Critical alerts | Severity contract, dedup/cooldown/grouping, digests, monthly per-rule alert-quality reports |
| Notification provider outage | Missed Critical alerts | Multi-channel fallback, receipts, dead-letter monitoring, second SMS provider |
| Poor connectivity on sites | Data gaps | Tracker store-and-forward (days of buffer), offline-first apps, `unknown` state instead of guessed hours |
| GPS jamming or spoofing on high-value machines | Theft | Jamming detection events, cell-ID fallback, BLE presence, tamper inputs |
| Map, routing or traffic licensing cost at scale | Margin | Self-hosted OpenMapTiles + Valhalla; commercial traffic only where it adds value |
| Monolith becomes a bottleneck | Delivery speed | Enforced module boundaries, events at seams, split by measured need |
| Data protection of operator tracking | Legal | Working-time-only tracking, DPAs, pseudonymous operator IDs in long-term records |

---

*Prepared by Molti Denchi with AI assistance. All data is synthetic; map data © OpenStreetMap contributors.*
