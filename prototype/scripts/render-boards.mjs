// Renders the contest "blueprint boards" (1600 px wide PNG summaries of docs/blueprint.md).
// Usage: node scripts/render-boards.mjs <out-dir>   (PW_CHANNEL=chrome to use an installed Chrome)
// Every number here comes from the tested Python engine (core/) or the blueprint document.
import { mkdirSync, readFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import { chromium } from "@playwright/test";

const here = dirname(fileURLToPath(import.meta.url));
const nm = resolve(here, "../node_modules");
const out = resolve(process.argv[2] ?? join(here, "../../docs/boards"));
mkdirSync(out, { recursive: true });
const core = JSON.parse(readFileSync(join(here, "../src/data/core-results.json"), "utf8"));

const font = (pkg, f) => pathToFileURL(join(nm, "@fontsource", pkg, "files", f)).href;
const css = `
@font-face { font-family: Barlow; font-weight: 400; src: url(${font("barlow", "barlow-latin-400-normal.woff2")}); }
@font-face { font-family: Barlow; font-weight: 600; src: url(${font("barlow", "barlow-latin-600-normal.woff2")}); }
@font-face { font-family: Barlow; font-weight: 700; src: url(${font("barlow", "barlow-latin-700-normal.woff2")}); }
@font-face { font-family: BSC; font-weight: 600; src: url(${font("barlow-semi-condensed", "barlow-semi-condensed-latin-600-normal.woff2")}); }
@font-face { font-family: BSC; font-weight: 700; src: url(${font("barlow-semi-condensed", "barlow-semi-condensed-latin-700-normal.woff2")}); }
:root { --ink:#1d252c; --ground:#e8ebe8; --card:#fff; --line:#d3d8d4; --muted:#5b6670; --amber:#f2b705;
  --green:#2e7d32; --idle:#c17f1e; --red:#c62828; --blue:#2f6fa8; --violet:#6a4fb3; }
* { box-sizing: border-box; }
body { margin:0; background:var(--ground); font:18px/1.4 Barlow, "DejaVu Sans", sans-serif; color:var(--ink); }
.board { width:1600px; padding:0 0 28px; }
header { background:var(--ink); color:#fff; padding:26px 44px 22px; display:flex; justify-content:space-between; align-items:flex-end; }
header h1 { font:700 44px/1 BSC, Barlow, sans-serif; margin:0; }
header p { margin:8px 0 0; color:#c9d0d6; font-size:19px; }
header .tag { text-align:right; font-size:16px; color:#c9d0d6; line-height:1.5; }
header .tag b { color:var(--amber); font-weight:600; }
.stripe { height:12px; background:repeating-linear-gradient(-45deg,var(--ink) 0 14px,var(--amber) 14px 28px); }
main { padding:26px 44px 0; display:grid; gap:20px; }
.card { background:var(--card); border:1px solid var(--line); border-radius:8px; padding:18px 22px; }
h2 { font:700 25px/1.1 BSC, Barlow, sans-serif; margin:0 0 12px; }
h3 { font:600 19px/1.2 BSC, Barlow, sans-serif; margin:0 0 6px; }
.muted { color:var(--muted); }
.small { font-size:15.5px; }
table { width:100%; border-collapse:collapse; font-size:16.5px; }
th, td { text-align:left; padding:6px 8px; border-bottom:1px solid var(--line); vertical-align:top; }
th { font-weight:600; color:var(--muted); font-size:15px; }
td.r, th.r { text-align:right; font-variant-numeric:tabular-nums; }
tr.total td { font-weight:700; border-top:2px solid var(--ink); border-bottom:0; }
code, .mono { font:15px/1.45 "DejaVu Sans Mono", monospace; }
.chip { display:inline-block; background:#eef1f3; border:1px solid #d5dbe0; border-radius:999px; padding:1px 9px; font-size:14px; margin:1px 2px; white-space:nowrap; }
.chip.a { background:#fff4cc; border-color:#e5c34a; }
.pill { display:inline-block; border-radius:4px; padding:1px 8px; font-weight:600; font-size:14px; color:#fff; }
.crit { background:var(--red); } .high { background:var(--idle); } .info { background:var(--blue); }
ul { margin:6px 0 0; padding-left:20px; } li { margin:3px 0; }
.foot { padding:16px 44px 0; color:var(--muted); font-size:15px; display:flex; justify-content:space-between; }
.g2 { display:grid; grid-template-columns:1fr 1fr; gap:20px; }
.g3 { display:grid; grid-template-columns:repeat(3,1fr); gap:20px; }
.g32 { display:grid; grid-template-columns:3fr 2fr; gap:20px; }
.big { font:700 36px/1 BSC, Barlow, sans-serif; } .bad { color:var(--red); }
/* architecture */
.lanes { display:grid; grid-template-columns:1fr 34px 1.05fr 34px 1fr 34px 1.25fr 34px 1.05fr; align-items:stretch; }
.lane { background:#f6f7f6; border:1px solid var(--line); border-radius:8px; padding:12px; display:flex; flex-direction:column; gap:9px; }
.lane > h3 { text-align:center; margin-bottom:2px; }
.box { background:#fff; border:1.5px solid var(--ink); border-radius:6px; padding:8px 10px; font-size:15.5px; line-height:1.3; }
.box b { display:block; font-size:16.5px; }
.box.acc { border-color:var(--amber); box-shadow:inset 5px 0 0 var(--amber); }
.box.later { border-style:dashed; color:var(--muted); }
.arrow { display:flex; align-items:center; justify-content:center; font-size:30px; color:var(--ink); }
.bits { display:flex; font:14px/1.2 "DejaVu Sans Mono", monospace; margin:8px 0; }
.bits div { border:1.5px solid var(--ink); border-left-width:0; padding:6px 4px; text-align:center; }
.bits div:first-child { border-left-width:1.5px; }
.bits small { display:block; font:12px Barlow, sans-serif; color:var(--muted); margin-top:3px; }
.flow { display:flex; align-items:center; gap:8px; flex-wrap:wrap; font-size:15.5px; }
.flow .box { padding:6px 9px; }
.esc { display:flex; gap:0; margin:10px 0 4px; }
.esc div { flex:1; padding:8px 10px; border-left:4px solid var(--red); background:#fbeaea; margin-right:6px; font-size:15.5px; }
.bar { height:12px; border-radius:3px; display:inline-block; vertical-align:middle; }
.gantt { position:relative; }
.grow { display:grid; grid-template-columns:330px 1fr; align-items:center; margin:5px 0; font-size:16px; }
.track { position:relative; height:24px; background:repeating-linear-gradient(90deg,#f1f3f1 0 calc(100%/6.5 - 1px),#dfe3df calc(100%/6.5 - 1px) calc(100%/6.5)); border-radius:3px; }
.seg { position:absolute; top:3px; bottom:3px; border-radius:3px; }
`;

const page = (title, sub, body) => `<!doctype html><html lang="en"><head><meta charset="utf-8"><style>${css}</style></head><body>
<div class="board"><header><div><h1>${title}</h1><p>${sub}</p></div>
<div class="tag"><b>Construction Fleet Platform</b><br>Technical blueprint by Molti Denchi<br>Synthetic data only</div></header>
<div class="stripe"></div><main>${body}</main>
<div class="foot"><span>Full blueprint, SQL and tests: github.com/moltidenchi/construction-fleet-blueprint (docs/blueprint.md)</span><span>Live prototype: moltidenchi.github.io/construction-fleet-blueprint</span></div>
</div></body></html>`;

const eur = (v) =>
  `${Number(v) < 0 ? "−" : ""}€${Math.abs(Number(v)).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
const day = (iso) =>
  new Date(`${iso}T12:00:00Z`).toLocaleDateString("en-GB", { weekday: "short", day: "numeric", month: "short", timeZone: "UTC" });
const eur0 = (v) => `€${Math.round(Number(v)).toLocaleString("en-US")}`;

// ---------- 1. Architecture ----------
const arch = page(
  "Architecture",
  "Modular monolith + event stream. Buy trackers, run Traccar first, split services only when a metric demands it.",
  `<div class="card"><div class="lanes">
  <div class="lane"><h3>Field</h3>
    <div class="box"><b>CAN/J1939 trackers</b>listen-only, ignition, I/O, BLE, backup battery</div>
    <div class="box"><b>OBD-II trackers</b>cars and pickups, ISO 15765-4</div>
    <div class="box"><b>Battery trackers</b>trailers, attachments</div>
    <div class="box"><b>BLE tags</b>tools, buckets, breakers</div>
    <div class="box"><b>OEM telematics</b>AEMP 2.0 / ISO 15143-3</div>
    <div class="box"><b>Mobile apps</b>drivers, operators: POD, inspections, offline</div></div>
  <div class="arrow">→</div>
  <div class="lane"><h3>Ingestion</h3>
    <div class="box acc"><b>Traccar</b>200+ tracker protocols on day one</div>
    <div class="box"><b>AEMP poller</b>per OEM account</div>
    <div class="box later"><b>Go gateways (later)</b>TCP/UDP/MQTT decoders for top protocols at scale</div>
    <div class="box"><b>Normaliser</b>units, J1939 NA/error ranges, plausibility, quality flags</div></div>
  <div class="arrow">→</div>
  <div class="lane"><h3>NATS JetStream</h3>
    <div class="box"><b>telemetry.raw</b>&lt;tenant&gt;.&lt;device&gt;</div>
    <div class="box"><b>telemetry.normalized</b>replayable, per-consumer ack</div>
    <div class="box"><b>domain events</b>engine.state_changed, delivery.*, ledger.appended</div>
    <div class="box later"><b>Redpanda/Kafka</b>at ~10k msg/s</div></div>
  <div class="arrow">→</div>
  <div class="lane"><h3>Processing and Core</h3>
    <div class="box"><b>Workers</b>engine state + hours, trips, geofences, ETA, alert rules</div>
    <div class="box acc"><b>FastAPI modular monolith</b>assets · projects · logistics · rental · billing · alerts · plans</div>
    <div class="box"><b>REST/OpenAPI + WebSocket/SSE</b>tenant-scoped streams</div>
    <div class="box"><b>Notification outbox</b>push → SMS → voice, receipts, DLQ</div></div>
  <div class="arrow">→</div>
  <div class="lane"><h3>Data and Clients</h3>
    <div class="box acc"><b>PostgreSQL 17</b>PostGIS + TimescaleDB, RLS, hash-chained ledger</div>
    <div class="box"><b>Redis</b>live positions, rate limits, fan-out</div>
    <div class="box"><b>S3</b>photos, signatures, PDFs (KMS)</div>
    <div class="box"><b>Web portals</b>React + MapLibre, offline packs</div>
    <div class="box"><b>Kotlin / Swift apps</b>background location, BLE, sync</div></div>
  </div></div>
  <div class="g3">
    <div class="card"><h2>Why This Shape</h2><ul class="small">
      <li>One deployable unit and one transaction boundary for business rules</li>
      <li>Workers already run separately, so they can be rewritten in Go without touching modules</li>
      <li>Split order when needed: ingestion → alerts (latency SLO) → billing (batch)</li></ul></div>
    <div class="card"><h2>Latency Budget</h2><ul class="small">
      <li>Device → screen design target: &lt; 2 s p50; 5 s position updates set by the tracker interval</li>
      <li>Critical alert delivery: p95 ≤ 60 s, measured condition-true → provider-accepted</li>
      <li>Redis holds the latest position; WebSocket fan-out per tenant channel</li></ul></div>
    <div class="card"><h2>AWS + Terraform</h2><ul class="small">
      <li>Pilot: one VM or ECS service, RDS, single NATS node</li>
      <li>Growth (5k assets): ECS per worker type, RDS + replica, 3-node NATS</li>
      <li>Scale (50k): Go gateways, Redpanda, sharded Timescale, ClickHouse, EKS</li></ul></div>
  </div>`,
);

// ---------- 2. Data model ----------
const ent = (name, cols, acc = false) =>
  `<div class="box${acc ? " acc" : ""}"><b>${name}</b><span class="mono" style="font-size:13px">${cols}</span></div>`;
const data = page(
  "Data Model and Tenant Isolation",
  "PostgreSQL 17 + PostGIS + TimescaleDB. Full DDL in docs/sql/schema.sql, checked in CI against a real database.",
  `<div class="g32">
  <div class="card"><h2>Core Entities</h2>
    <div style="display:grid;grid-template-columns:repeat(4,1fr);gap:10px">
      <div style="display:grid;gap:10px;align-content:start"><h3>Organisation</h3>
        ${ent("tenant", "id, name, plan")}${ent("customer", "tenant_id, name")}${ent("user_account", "role, customer_id, tz, lang, quiet hours")}${ent("operator", "badge_token, licence")}${ent("certification", "operator/asset, expires")}</div>
      <div style="display:grid;gap:10px;align-content:start"><h3>Assets and Projects</h3>
        ${ent("asset_class", "capacity_t, compatible")}${ent("asset", "ownership: owned | rented_in | rented_out")}${ent("device", "imei, protocol, profile")}${ent("project / site", "site.geofence geography")}${ent("assignment", "EXCLUDE overlapping periods")}${ent("maintenance_window", "suppresses alerts")}</div>
      <div style="display:grid;gap:10px;align-content:start"><h3>Telemetry (hypertables)</h3>
        ${ent("position", "ts, geog, speed, quality")}${ent("signal", "ts, spn/pid, value, raw, quality")}${ent("engine_state_interval", "off | idle | productive | unknown")}${ent("daily_engine_hours", "continuous aggregate")}<div class="small muted">Compressed after 7 days; raw retention 90 days.</div></div>
      <div style="display:grid;gap:10px;align-content:start"><h3>Commercial and Alerts</h3>
        ${ent("hours_ledger", "seq, period, hours, prev_hash, entry_hash", true)}${ent("rental_contract", "rate card, caps, limits")}${ent("invoice / invoice_line", "")}${ent("invoice_line_evidence", "line → ledger entry", true)}${ent("supplier_invoice_line", "reconciled")}${ent("delivery / proof_of_delivery", "photo, signature")}${ent("alert_rule / alert / alert_event", "append-only audit")}</div>
    </div></div>
  <div style="display:grid;gap:20px">
    <div class="card"><h2>Immutable Hours Ledger</h2>
      <div class="flow"><div class="box">L000101<br><span class="mono" style="font-size:12px">h = sha256(000… ‖ payload)</span></div>→<div class="box">L000102<br><span class="mono" style="font-size:12px">h = sha256(h₁ ‖ payload)</span></div>→<div class="box">…</div></div>
      <ul class="small">
        <li>Trigger assigns a gap-free per-tenant <code>seq</code> under an advisory lock</li>
        <li>UPDATE / DELETE / TRUNCATE rejected, even for the owner</li>
        <li>Corrections = new adjustment rows; approver must differ from creator</li>
        <li>No overlapping usage per asset (GiST exclusion)</li>
        <li><code>verify_ledger()</code> recomputes the chain; epoch payload, so the time zone cannot change the hash</li></ul></div>
    <div class="card"><h2>Two-Layer Isolation</h2><ul class="small">
      <li><b>RLS</b> with a RESTRICTIVE tenant policy + FORCE; extra customer_scope policy for portal users</li>
      <li><b>Roles:</b> fleet_app (no DDL, no ledger UPDATE), fleet_ingest (telemetry only, no invoices)</li>
      <li><b>Finding:</b> TimescaleDB refuses continuous aggregates and compression on RLS tables, so telemetry has no RLS, no grants for the app, and is read through tenant-filtered <code>security_barrier</code> views</li></ul></div>
  </div></div>
  <div class="card small"><b>Verified in CI</b> (docs/sql/test_schema.sql on timescaledb-ha:pg17): cross-tenant reads and inserts blocked · customer scope · ledger overlap and four-eyes rejections · gap-free seq · no UPDATE even as owner · chain verifies under America/Santiago · tamper detected · PostGIS geofence · telemetry only via views · ingest role cannot read invoices</div>`,
);

// ---------- 3. Device integration ----------
const device = page(
  "Device Integration and Decoding",
  "Buy commercial trackers, read the bus without ever writing to it. Decoders implemented and tested in core/src/fleetcore.",
  `<div class="g2">
  <div class="card"><h2>J1939 29-bit Identifier</h2>
    <div class="bits"><div style="width:12%">3<small>priority</small></div><div style="width:8%">1<small>EDP/R</small></div><div style="width:8%">1<small>DP</small></div><div style="width:24%">8<small>PDU format</small></div><div style="width:24%">8<small>PDU specific</small></div><div style="width:24%">8<small>source addr</small></div></div>
    <p class="small muted" style="margin:4px 0 10px">PF &lt; 240: PS is a destination address (PDU1). PF ≥ 240: PS is part of the PGN (PDU2).</p>
    <table><tr><th>PGN</th><th>Name</th><th>SPN</th><th>Scaling</th></tr>
      <tr><td>61444</td><td>EEC1</td><td>190 engine speed</td><td>0.125 rpm/bit</td></tr>
      <tr><td>65253</td><td>HOURS</td><td>247 engine hours</td><td>0.05 h/bit</td></tr>
      <tr><td>65262</td><td>ET1</td><td>110 coolant temp</td><td>1 °C, −40</td></tr>
      <tr><td>65266</td><td>LFE</td><td>183 fuel rate</td><td>0.05 L/h</td></tr>
      <tr><td>65276</td><td>DD</td><td>96 fuel level</td><td>0.4 %/bit</td></tr>
      <tr><td>65265</td><td>CCVS</td><td>84 wheel speed</td><td>1/256 km/h</td></tr>
      <tr><td>65217</td><td>VDHR</td><td>917 total distance</td><td>5 m/bit</td></tr>
      <tr><td>65226</td><td>DM1</td><td>lamps + DTCs</td><td>SPN 19 b, FMI 5 b, OC 7 b</td></tr></table></div>
  <div class="card"><h2>Real Decodes (asserted in core/tests)</h2>
    <table><tr><th>CAN ID / data</th><th>Decoded</th></tr>
      <tr><td class="mono">0CF00400<br>F0 7D 7D 60 3B FF FF FF</td><td>PGN 61444 EEC1, SA 0<br><b>engine speed 1900 rpm</b> (0x3B60 × 0.125)</td></tr>
      <tr><td class="mono">18FEEE00<br>94 FF FF FF …</td><td>PGN 65262 ET1: <b>coolant 108 °C</b><br>fuel and oil temp: <span class="chip">not available</span> → excluded</td></tr>
      <tr><td class="mono">18FEE500<br>2C 1D 04 00 FF FF FF FF</td><td>PGN 65253: <b>engine hours 13,480.6 h</b><br>revolutions: <span class="chip">not available</span></td></tr>
      <tr><td class="mono">18FECA00<br>10 FF 6E 00 00 03 FF FF</td><td>DM1: <b>red stop lamp ON</b><br>DTC SPN 110 FMI 0 (above normal, most severe), OC 3</td></tr>
      <tr><td class="mono">OBD 41 0C 1A F8</td><td>Mode 01 PID 0C: <b>1726 rpm</b></td></tr>
      <tr><td class="mono">OBD 41 05 7B</td><td>Mode 01 PID 05: <b>coolant 83 °C</b></td></tr></table>
    <p class="small muted" style="margin:8px 0 0">Value status per J1939-71: 0xFE error, 0xFF not available, stored with a quality flag, never used in calculations. Multi-DTC DM1 reassembled from TP.BAM / observed RTS-CTS without transmitting.</p></div>
  </div>
  <div class="g3">
    <div class="card"><h2>Hardware Mix</h2><ul class="small">
      <li><b>Heavy plant:</b> CAN tracker, contactless reader or Y-cable, iButton/RFID operator ID</li>
      <li><b>Cars, pickups:</b> OBD-II (ISO 15765-4, ISO-TP, PID discovery, VIN, DTCs)</li>
      <li><b>Non-CAN plant:</b> engine-run input (alternator D+) + analog fuel sender</li>
      <li><b>Trailers:</b> multi-year battery trackers · <b>Tools:</b> BLE tags</li>
      <li><b>OEM fleets:</b> AEMP 2.0 polling, no hardware</li></ul></div>
    <div class="card" style="border-color:var(--amber);box-shadow:inset 6px 0 0 var(--amber)"><h2>Never Harm the Machine</h2><ul class="small">
      <li>Listen-only CAN controller: no frames, no ACKs</li>
      <li><b>Never add termination to a live CAN bus</b> (120 Ω ×3 → 40 Ω)</li>
      <li>Installer app records CAN-H/L resistance (~60 Ω, ignition off) before/after</li>
      <li>Fused, ISO 7637-2 protected supply; deep sleep; backup battery</li>
      <li>OBD polling ≤ 1 request / 10 s / PID</li></ul></div>
    <div class="card"><h2>Productive vs Idle</h2><ul class="small">
      <li><b>Idle:</b> ignition on, rpm ≥ 400, load &lt; 30 %, speed &lt; 3 km/h</li>
      <li><b>Productive:</b> load ≥ 30 % (or work input), or travelling</li>
      <li><b>Unknown:</b> gap &gt; 300 s or invalid sample, never guessed</li>
      <li>Debounce 60 s; rules per asset class</li>
      <li>Daily check against hour meter SPN 247; &gt; 5 % gap → review queue</li></ul></div>
  </div>`,
);

// ---------- 4. Billing ----------
const inv = core.invoice;
const invRows = inv.lines
  .map(
    (l) =>
      `<tr><td>${l.line_no}</td><td style="white-space:nowrap">${l.day ? day(l.day) : "week 1"}</td><td>${l.description}</td><td class="r" style="white-space:nowrap">${Number(l.quantity)} ${l.unit}</td><td class="r">${eur(l.amount)}</td><td>${l.evidence.map((e) => `<span class="chip${e.startsWith("L") ? "" : " a"}">${e}</span>`).join("")}</td></tr>`,
  )
  .join("");
const rec = core.reconciliation;
const FINDING = {
  overbilled_hours: "Hours above telemetry",
  billed_not_chargeable_day: "Billed on a non-chargeable day",
  standby_billed_as_working: "Standby billed as working",
  rate_mismatch: "Rate differs from contract",
  day_cap_not_applied: "Daily cap not applied",
  duplicate_line: "Duplicate line",
  no_usage_evidence: "No usage recorded",
  period_cap_not_applied: "Weekly cap not applied",
};
const recRows = rec.discrepancies
  .map((f) => `<tr><td style="white-space:nowrap">${f.supplier_ref ?? "period"}</td><td><b>${FINDING[f.finding] ?? f.finding}</b><br><span class="muted small">${f.detail}</span></td><td class="r">${eur(f.disputed_amount)}</td></tr>`)
  .join("");
const billing = page(
  "Billing Worked Example",
  "Every invoice line is rated from the immutable hours ledger and carries its evidence. Numbers asserted in core/tests/test_billing.py.",
  `<div class="g32">
  <div class="card"><h2>Customer Invoice: 20 t Excavator, Week of 2 Mar 2026</h2>
    <p class="small muted" style="margin:0 0 8px">Rate card: €95/h · day cap €620 · week cap €2,480 · 28-day cap €7,440 · min 4 h · overtime &gt; 8 h ×1.5 · standby 50 % · idle billable up to 25 % of productive · unused weekends free · breakdown not chargeable</p>
    <table><tr><th>#</th><th>Day</th><th>Rating</th><th class="r">Qty</th><th class="r">Amount</th><th>Evidence</th></tr>${invRows}
    <tr class="total"><td></td><td colspan="3">Total (${Number(inv.billable_hours)} billable hours)</td><td class="r">${eur(inv.total)}</td><td></td></tr></table></div>
  <div style="display:grid;gap:20px;align-content:start">
    <div class="card"><h2>Rented-In: Supplier Invoice Check</h2>
      <div class="g3" style="gap:10px;margin-bottom:10px"><div><div class="big">${eur0(rec.supplier_total)}</div><span class="small muted">supplier billed</span></div><div><div class="big">${eur0(rec.expected_total)}</div><span class="small muted">our ledger rated</span></div><div><div class="big bad">${eur0(rec.disputed_total)}</div><span class="small muted">disputed, fully explained</span></div></div>
      <table>${recRows}<tr class="total"><td colspan="2">Disputed</td><td class="r">${eur(rec.disputed_total)}</td></tr></table></div>
    <div class="card"><h2>Also in the Engine</h2><ul class="small">
      <li>Platform subscriptions per tracked asset, metered usage, plan limits, dunning</li>
      <li>Chargebacks to project and cost code from the active assignment</li>
      <li>Contract-limit warnings at 90 %; Decimal money, half-up rounding</li>
      <li>Accounting exports: CSV, DATEV, Xero/QuickBooks API</li></ul></div>
  </div></div>`,
);

// ---------- 5. Alerts + plans ----------
const label = Object.fromEntries(core.options.map((o) => [o.option_id, o.label]));
const planRows = core.ranking
  .map((o) =>
    !o.feasible
      ? `<tr class="muted"><td>–</td><td>${label[o.option_id]}</td><td colspan="6">excluded: ${o.reasons.join("; ")}</td></tr>`
      : `<tr><td><b>${o.rank}</b></td><td>${label[o.option_id]}</td><td class="r">${Number(o.delay_h).toFixed(1)} h</td><td class="r">${eur0(o.direct_cost)}</td><td class="r">${eur0(o.idle_crew_cost)}</td><td class="r">${eur0(o.penalty_exposure)}</td><td class="r"><b>${eur0(o.total_cost)}</b></td><td class="r"><b>${Number(o.score).toFixed(2)}</b></td></tr>`,
  )
  .join("");
const alerts = page(
  "Alerts and Alternative-Plan Engine",
  "Every alert explains the event, its estimated cost and the recommended action. Recovery options are ranked, explained and re-weightable.",
  `<div class="g2">
  <div class="card"><h2>Severity Contract</h2>
    <table><tr><td><span class="pill crit">Critical</span></td><td>Push + SMS now, ignores quiet hours, must be acknowledged; escalates; snooze only after ack</td></tr>
      <tr><td><span class="pill high">High</span></td><td>Push now, reminder every 30 min until acknowledged; deferred in quiet hours</td></tr>
      <tr><td><span class="pill info">Info</span></td><td>No push; in the daily digest</td></tr></table>
    <div class="esc"><div><b>0 min</b><br>site supervisor</div><div><b>+5 min</b><br>fleet manager</div><div><b>+15 min</b><br>operations director (voice)</div></div>
    <h3 style="margin-top:12px">No-Code Rule</h3>
    <div class="mono" style="background:#f6f7f6;border:1px solid var(--line);border-radius:6px;padding:8px 10px;font-size:14px;white-space:pre">event: engine_state   when: idle_min >= 20   for: 0s
scope: excavator, loader @ P-12   schedule: Mon-Fri 06-18
severity: high   notify: operator, site_supervisor
cooldown: 60m   group_by: project   suppress_in_maintenance
cost: idle_h × idle_cost_per_h</div>
    <p class="small" style="margin:10px 0 0"><b>Engine (tested):</b> dedup · cooldown · grouping · maintenance suppression · snooze · ack · assign · comment · resolve · append-only audit · offline heartbeat · language fallback · time zone and quiet hours · idempotent outbox → retries, receipts, channel fallback, dead-letter queue</p></div>
  <div class="card"><h2>Catalogue Coverage</h2>
    <table class="small"><tr><td><b>Health and safety</b></td><td>DM1/DTC faults, lamps, overheating, oil pressure, coolant, battery/fuel/DEF, services, inspections, defects, harsh braking, impact, rollover, speeding, seatbelt, certifications</td></tr>
      <tr><td><b>Security</b></td><td>unauthorised movement, after-hours use, geofence, stationary fuel loss, power cut, jamming, SIM removal, tamper, no assigned operator</td></tr>
      <tr><td><b>Operations</b></td><td>late arrival, predicted delay, idle with €/h, concrete discharge deadline, wind lifting limit, missing attachment (BLE), route deviation, restricted road, low bridge</td></tr>
      <tr><td><b>Delivery</b></td><td>dispatched, quantity discrepancy, revised ETA, arrived, POD, rejected</td></tr>
      <tr><td><b>Commercial</b></td><td>rental cap near, overdue return, idle rented-in, invoice discrepancy, unauthorised use, subscription limit, payment failure, dispute</td></tr>
      <tr><td><b>Device health</b></td><td>offline, low backup battery, no GNSS, missing CAN, data allowance, failed firmware, stale telemetry</td></tr></table>
    <div class="box acc" style="margin-top:10px"><b>Example: EX-07 overheating · Critical</b>Coolant 108 °C for 2 min, DM1 SPN 110 FMI 0 · est. cost €2,500 downtime · action: stop the engine, check coolant level and fan belt</div></div>
  </div>
  <div class="card"><h2>Alternative Plans: EX-07 Breaks Down at Riverside Trench</h2>
    <p class="small muted" style="margin:0 0 8px">Task needs a ≥ 20 t crawler excavator for 24 machine hours · crew waiting €210/h · 8 h schedule float, then €3,000/day damages · score = 1 − Σ wᵢ · normᵢ with weights cost 45 / time 35 / risk 20 (user-adjustable)</p>
    <table><tr><th>Rank</th><th>Option</th><th class="r">Resume in</th><th class="r">Direct</th><th class="r">Idle crew</th><th class="r">Penalty</th><th class="r">Total</th><th class="r">Score</th></tr>${planRows}</table>
    <p class="small" style="margin:8px 0 0">Selecting an option records who, when, weights and scores, then issues the updates: lowbed transfer, crew notice, customer ETA, revised schedule. Phase 3 adds failure and delay predictions as extra risk terms, so rankings stay explainable.</p></div>`,
);

// ---------- 6. Roadmap ----------
const seg = (start, len, color, label) =>
  `<div class="seg" style="left:calc(${start} * 100% / 52);width:calc(${len} * 100% / 52);background:${color}" title="${label}"></div>`;
const row = (label, s, l, c) => `<div class="grow"><span>${label}</span><div class="track">${seg(s, l, c, label)}</div></div>`;
const roadmap = page(
  "Roadmap, Effort and Risks",
  "Three phases, about 280 person-weeks (±25 %) for a team of about seven. Pilot customers get value after phase 1.",
  `<div class="card"><h2>Phased Plan (weeks from start)</h2>
    <div class="grow small muted"><span></span><div style="position:relative;height:20px">${[0, 8, 16, 24, 32, 40, 48, 52].map((w) => `<span style="position:absolute;left:calc(${w} * 100% / 52);transform:translateX(${w === 0 ? "0" : w === 52 ? "-100%" : "-50%"})">${w}</span>`).join("")}</div></div>
    ${row("<b>Phase 1</b> Foundations, auth, tenancy, CI/CD", 0, 4, "var(--green)")}
    ${row("Traccar ingestion, normaliser, live map", 4, 5, "var(--green)")}
    ${row("J1939/OBD decoding, engine hours", 4, 6, "var(--green)")}
    ${row("Assets, projects, assignments, dashboards; pilot", 10, 10, "var(--green)")}
    ${row("<b>Phase 2</b> Hours ledger and rental billing", 20, 6, "var(--idle)")}
    ${row("Alerts engine and notifications", 20, 6, "var(--idle)")}
    ${row("Logistics with POD, mobile apps", 20, 8, "var(--idle)")}
    ${row("Maintenance, alternative plans", 28, 8, "var(--idle)")}
    ${row("<b>Phase 3</b> Predictive models, optimisation", 36, 8, "var(--violet)")}
    ${row("OEM/AEMP connectors, sensors, video readiness", 36, 16, "var(--violet)")}
  </div>
  <div class="g2">
  <div class="card"><h2>Effort (person-weeks)</h2>
    <table><tr><th>Workstream</th><th class="r">P1</th><th class="r">P2</th><th class="r">P3</th></tr>
      <tr><td>Platform: tenancy, auth, CI/CD, IaC, observability</td><td class="r">14</td><td class="r">6</td><td class="r">4</td></tr>
      <tr><td>Ingestion and decoding</td><td class="r">16</td><td class="r">4</td><td class="r">10</td></tr>
      <tr><td>Telemetry processing</td><td class="r">14</td><td class="r">6</td><td class="r">6</td></tr>
      <tr><td>Business modules</td><td class="r">18</td><td class="r">26</td><td class="r">6</td></tr>
      <tr><td>Alerts and notifications</td><td class="r">4</td><td class="r">14</td><td class="r">4</td></tr>
      <tr><td>Alternative plans and predictions</td><td class="r">–</td><td class="r">8</td><td class="r">16</td></tr>
      <tr><td>Web portals</td><td class="r">18</td><td class="r">16</td><td class="r">8</td></tr>
      <tr><td>Mobile apps</td><td class="r">6</td><td class="r">20</td><td class="r">8</td></tr>
      <tr><td>QA, security, docs</td><td class="r">10</td><td class="r">10</td><td class="r">8</td></tr>
      <tr class="total"><td>Total ≈ 280</td><td class="r">100</td><td class="r">110</td><td class="r">70</td></tr></table>
    <p class="small muted" style="margin:8px 0 0">Team: tech lead, 2 backend (Python/Go), web, mobile, 0.5 DevOps, 0.5 QA, 0.5 design. Exit criteria per phase in docs/blueprint.md §14.</p></div>
  <div class="card"><h2>Top Technical Risks</h2>
    <table class="small"><tr><th>Risk</th><th>Mitigation</th></tr>
      <tr><td>Proprietary or missing PGNs</td><td>Per-model decoder definitions as data, AEMP feeds, run-input fallback</td></tr>
      <tr><td>Installation damages machines</td><td>Contactless readers, listen-only, no added termination, recorded bus resistance</td></tr>
      <tr><td>Hours disputes</td><td>Hour-meter reconciliation, review queue, four-eyes adjustments, evidence per line</td></tr>
      <tr><td>Timescale features vs RLS</td><td>View-only telemetry access, no base-table grants, CI isolation test</td></tr>
      <tr><td>Alert fatigue</td><td>Severity contract, dedup/cooldown/grouping, digests, rule-quality reports</td></tr>
      <tr><td>Notification outage</td><td>Channel fallback, receipts, dead-letter alarms, second SMS provider</td></tr>
      <tr><td>Poor site connectivity</td><td>Store-and-forward trackers, offline-first apps, "unknown" not guessed</td></tr>
      <tr><td>Map/routing cost at scale</td><td>Self-hosted OpenMapTiles + Valhalla truck routing</td></tr></table></div>
  </div>`,
);

const boards = [
  ["board-1-architecture", arch],
  ["board-2-data-model", data],
  ["board-3-device-integration", device],
  ["board-4-billing-example", billing],
  ["board-5-alerts-and-plans", alerts],
  ["board-6-roadmap-effort-risks", roadmap],
];
const browser = await chromium.launch({ channel: process.env.PW_CHANNEL || undefined });
const pg = await browser.newPage({ viewport: { width: 1600, height: 900 } });
for (const [name, html] of boards) {
  await pg.setContent(html, { waitUntil: "load" });
  await pg.evaluate(() => document.fonts.ready);
  await pg.locator(".board").screenshot({ path: join(out, `${name}.png`) });
  console.log(`wrote ${name}.png`);
}
await browser.close();
