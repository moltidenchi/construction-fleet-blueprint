-- Construction fleet platform: core schema (PostgreSQL 16 + PostGIS 3 + TimescaleDB 2)
-- Synthetic reference DDL. Run as the schema owner; the application connects as
-- `fleet_app`, which is subject to row-level security on every tenant table.
--
-- Conventions
--   * every tenant-owned row carries tenant_id and is protected by RLS
--   * the app sets `SET LOCAL app.tenant_id = '<uuid>'` per transaction (from the JWT)
--   * customers additionally get `app.customer_id`, limiting deliveries/invoices
--   * money is numeric(14,2); hours numeric(10,3); timestamps are timestamptz (UTC)

CREATE EXTENSION IF NOT EXISTS postgis;
CREATE EXTENSION IF NOT EXISTS timescaledb;
CREATE EXTENSION IF NOT EXISTS btree_gist;

CREATE SCHEMA IF NOT EXISTS app;

DO $$ BEGIN
  CREATE ROLE fleet_app NOLOGIN;      -- API / business services (RLS applies)
EXCEPTION WHEN duplicate_object THEN NULL; END $$;
DO $$ BEGIN
  CREATE ROLE fleet_ingest NOLOGIN;   -- telemetry writers (ingestion gateway, workers)
EXCEPTION WHEN duplicate_object THEN NULL; END $$;

-- Tenant context helpers. Missing setting => NULL => every policy evaluates false.
CREATE OR REPLACE FUNCTION app.current_tenant() RETURNS uuid
LANGUAGE sql STABLE AS $$
  SELECT nullif(current_setting('app.tenant_id', true), '')::uuid
$$;

CREATE OR REPLACE FUNCTION app.current_customer() RETURNS uuid
LANGUAGE sql STABLE AS $$
  SELECT nullif(current_setting('app.customer_id', true), '')::uuid
$$;

-- ------------------------------------------------------------------ tenancy
CREATE TABLE app.tenant (
  tenant_id     uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  name          text NOT NULL,
  plan          text NOT NULL DEFAULT 'starter' CHECK (plan IN ('starter','pro','enterprise')),
  asset_limit   int  NOT NULL DEFAULT 50,
  data_region   text NOT NULL DEFAULT 'eu-central-1',
  created_at    timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE app.customer (
  customer_id   uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id     uuid NOT NULL REFERENCES app.tenant,
  name          text NOT NULL,
  UNIQUE (tenant_id, customer_id)
);

CREATE TABLE app.user_account (
  user_id       uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id     uuid NOT NULL REFERENCES app.tenant,
  idp_subject   text NOT NULL,              -- OIDC `sub`; no passwords stored here
  role          text NOT NULL CHECK (role IN
                ('admin','fleet_manager','project_manager','dispatcher','operator',
                 'mechanic','finance','customer')),
  customer_id   uuid REFERENCES app.customer,
  locale        text NOT NULL DEFAULT 'en',
  time_zone     text NOT NULL DEFAULT 'UTC',
  quiet_from    time,                       -- High alerts deferred in this window
  quiet_to      time,
  UNIQUE (tenant_id, idp_subject),
  CHECK (role <> 'customer' OR customer_id IS NOT NULL)
);

-- ------------------------------------------------------------------ projects
CREATE TABLE app.project (
  project_id    uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id     uuid NOT NULL REFERENCES app.tenant,
  customer_id   uuid REFERENCES app.customer,
  code          text NOT NULL,
  name          text NOT NULL,
  starts_on     date,
  ends_on       date,
  penalty_per_day numeric(14,2) NOT NULL DEFAULT 0,
  UNIQUE (tenant_id, code)
);

CREATE TABLE app.site (
  site_id       uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id     uuid NOT NULL REFERENCES app.tenant,
  project_id    uuid NOT NULL REFERENCES app.project,
  name          text NOT NULL,
  geofence      geography(MultiPolygon, 4326) NOT NULL,
  approved_hours jsonb NOT NULL DEFAULT '{"mon-fri":["06:00","20:00"]}'
);
CREATE INDEX site_geofence_gix ON app.site USING gist (geofence);

CREATE TABLE app.cost_code (
  cost_code_id  uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id     uuid NOT NULL REFERENCES app.tenant,
  project_id    uuid NOT NULL REFERENCES app.project,
  code          text NOT NULL,
  description   text NOT NULL,
  UNIQUE (project_id, code)
);

-- ------------------------------------------------------------------ assets
CREATE TABLE app.asset_class (
  asset_class   text PRIMARY KEY,           -- global catalogue, not tenant data
  category      text NOT NULL CHECK (category IN
                ('vehicle','earthmoving','lifting','power','trailer','attachment','tool')),
  hours_rules   jsonb NOT NULL DEFAULT '{}' -- defaults for the productive/idle classifier
);

CREATE TABLE app.asset (
  asset_id      uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id     uuid NOT NULL REFERENCES app.tenant,
  code          text NOT NULL,              -- fleet number, e.g. EX-07
  asset_class   text NOT NULL REFERENCES app.asset_class,
  make          text, model text, year smallint,
  serial_or_vin text,
  ownership     text NOT NULL CHECK (ownership IN ('owned','rented_in','leased')),
  status        text NOT NULL DEFAULT 'available' CHECK (status IN
                ('available','assigned','in_transit','maintenance','broken_down','off_hire','retired')),
  specs         jsonb NOT NULL DEFAULT '{}', -- operating weight, lift capacity, kVA ...
  hourly_cost   numeric(14,2),              -- internal chargeback rate
  idle_cost_per_h numeric(14,2),
  replacement_value numeric(14,2),
  parent_asset_id uuid REFERENCES app.asset, -- attachments mounted on a carrier
  UNIQUE (tenant_id, code)
);

CREATE TABLE app.device (
  device_id     uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id     uuid NOT NULL REFERENCES app.tenant,
  asset_id      uuid REFERENCES app.asset,
  kind          text NOT NULL CHECK (kind IN ('gps_can','obd_dongle','ble_tag','battery_tracker','oem_aemp')),
  protocol      text NOT NULL,              -- traccar protocol name or 'aemp2'
  hardware_id   text NOT NULL,              -- IMEI / BLE MAC / OEM serial
  firmware      text,
  provisioned_at timestamptz,
  last_seen_at  timestamptz,
  UNIQUE (protocol, hardware_id)            -- global: a device belongs to exactly one tenant
);

CREATE TABLE app.operator (
  operator_id   uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id     uuid NOT NULL REFERENCES app.tenant,
  badge_token   text,                       -- RFID / iButton id read by the tracker
  display_name  text NOT NULL,
  UNIQUE (tenant_id, badge_token)
);

CREATE TABLE app.certification (
  certification_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id     uuid NOT NULL REFERENCES app.tenant,
  operator_id   uuid REFERENCES app.operator,
  asset_id      uuid REFERENCES app.asset,  -- equipment inspections (e.g. crane LOLER)
  kind          text NOT NULL,
  valid_until   date NOT NULL,
  CHECK ((operator_id IS NULL) <> (asset_id IS NULL))
);

-- An asset can be on only one project at a time: enforced by an exclusion constraint.
CREATE TABLE app.assignment (
  assignment_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id     uuid NOT NULL REFERENCES app.tenant,
  asset_id      uuid NOT NULL REFERENCES app.asset,
  project_id    uuid NOT NULL REFERENCES app.project,
  cost_code_id  uuid REFERENCES app.cost_code,
  operator_id   uuid REFERENCES app.operator,
  during        tstzrange NOT NULL,
  planned_hours_per_day numeric(5,2),
  EXCLUDE USING gist (asset_id WITH =, during WITH &&)
);

CREATE TABLE app.maintenance_window (
  window_id     uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id     uuid NOT NULL REFERENCES app.tenant,
  asset_id      uuid NOT NULL REFERENCES app.asset,
  during        tstzrange NOT NULL,
  reason        text NOT NULL
);

-- ------------------------------------------------------------------ telemetry (TimescaleDB)
-- Raw readings are kept exactly as received, with quality flags; nothing is overwritten.
-- TimescaleDB does not allow compression (columnstore) or continuous aggregates on
-- tables with row security. Telemetry hypertables therefore have NO grants for the
-- application role; it reads them only through tenant-filtered security-barrier views
-- (see "telemetry access" below), and only fleet_ingest may insert.
CREATE TABLE app.position (
  tenant_id     uuid NOT NULL,
  asset_id      uuid NOT NULL,
  ts            timestamptz NOT NULL,
  device_id     uuid NOT NULL,
  geom          geography(Point, 4326) NOT NULL,
  speed_kmh     real,
  heading       smallint,
  hdop          real,
  ignition      boolean,
  quality       smallint NOT NULL DEFAULT 0, -- bit flags: 1 no-fix, 2 jump, 4 jamming suspected
  received_at   timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (asset_id, ts)
);
SELECT create_hypertable('app.position', 'ts', chunk_time_interval => interval '1 day');

CREATE TABLE app.signal (
  tenant_id     uuid NOT NULL,
  asset_id      uuid NOT NULL,
  ts            timestamptz NOT NULL,
  source        text NOT NULL,               -- 'j1939', 'obd2', 'aemp2', 'analog', 'ble'
  param         text NOT NULL,               -- 'spn:190', 'pid:0x0C', 'aemp:CumulativeOperatingHours'
  value         double precision,            -- NULL when not available / error
  raw           bigint,
  status        text NOT NULL CHECK (status IN ('valid','not_available','error','reserved','rejected')),
  PRIMARY KEY (asset_id, param, ts)
);
SELECT create_hypertable('app.signal', 'ts', chunk_time_interval => interval '1 day');

CREATE TABLE app.engine_state_interval (
  tenant_id     uuid NOT NULL,
  asset_id      uuid NOT NULL,
  started_at    timestamptz NOT NULL,
  ended_at      timestamptz NOT NULL,
  state         text NOT NULL CHECK (state IN ('off','idle','productive','unknown')),
  rules_version int NOT NULL,
  PRIMARY KEY (asset_id, started_at),
  CHECK (ended_at > started_at)
);
SELECT create_hypertable('app.engine_state_interval', 'started_at',
                         chunk_time_interval => interval '7 days');

-- ------------------------------------------------------------------ immutable hours ledger
CREATE TABLE app.hours_ledger (
  tenant_id     uuid NOT NULL REFERENCES app.tenant,
  seq           bigint NOT NULL,             -- per-tenant, gap-free, assigned by trigger
  entry_id      uuid NOT NULL DEFAULT gen_random_uuid() UNIQUE,
  asset_id      uuid NOT NULL REFERENCES app.asset,
  kind          text NOT NULL CHECK (kind IN ('usage','adjustment','approval','rejection')),
  period        tstzrange,
  productive_h  numeric(10,3) NOT NULL DEFAULT 0,
  idle_h        numeric(10,3) NOT NULL DEFAULT 0,
  source        text NOT NULL,
  actor         text NOT NULL,
  reason        text NOT NULL DEFAULT '',
  references_entry uuid REFERENCES app.hours_ledger (entry_id),
  evidence      text[] NOT NULL DEFAULT '{}',
  idempotency_key text,
  recorded_at   timestamptz NOT NULL DEFAULT now(),
  prev_hash     bytea NOT NULL,
  hash          bytea NOT NULL,
  PRIMARY KEY (tenant_id, seq),
  UNIQUE (tenant_id, idempotency_key),
  CHECK (kind <> 'usage' OR (period IS NOT NULL AND productive_h >= 0 AND idle_h >= 0)),
  CHECK (kind <> 'adjustment' OR (references_entry IS NOT NULL AND reason <> '')),
  CHECK (kind NOT IN ('approval','rejection') OR references_entry IS NOT NULL),
  -- usage for one asset can never overlap: no double counting
  EXCLUDE USING gist (asset_id WITH =, period WITH &&) WHERE (kind = 'usage')
);

CREATE OR REPLACE FUNCTION app.ledger_payload(e app.hours_ledger) RETURNS bytea
LANGUAGE sql IMMUTABLE AS $$
  -- epoch seconds, not timestamptz text: the hash must not depend on the session TimeZone
  SELECT convert_to(concat_ws('|', e.tenant_id, e.seq, e.entry_id, e.asset_id, e.kind,
         extract(epoch FROM lower(e.period)), extract(epoch FROM upper(e.period)),
         e.productive_h, e.idle_h, e.source, e.actor, e.reason, e.references_entry,
         array_to_string(e.evidence, ','), extract(epoch FROM e.recorded_at)), 'UTF8')
$$;

CREATE OR REPLACE FUNCTION app.ledger_before_insert() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE last app.hours_ledger;
BEGIN
  -- serialise appends per tenant so seq and the hash chain stay gap-free
  PERFORM pg_advisory_xact_lock(hashtextextended(NEW.tenant_id::text, 0));
  SELECT * INTO last FROM app.hours_ledger
   WHERE tenant_id = NEW.tenant_id ORDER BY seq DESC LIMIT 1;
  NEW.seq       := coalesce(last.seq, 0) + 1;
  NEW.prev_hash := coalesce(last.hash, '\x00'::bytea);
  NEW.recorded_at := date_trunc('milliseconds', NEW.recorded_at);
  NEW.hash      := sha256(NEW.prev_hash || app.ledger_payload(NEW));
  IF NEW.kind IN ('approval','rejection') AND EXISTS (
       SELECT 1 FROM app.hours_ledger a
        WHERE a.entry_id = NEW.references_entry AND a.actor = NEW.actor) THEN
    RAISE EXCEPTION 'four-eyes rule: % cannot decide their own adjustment', NEW.actor;
  END IF;
  RETURN NEW;
END $$;

CREATE OR REPLACE FUNCTION app.reject_mutation() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
  RAISE EXCEPTION 'hours_ledger is append-only: % rejected; post an adjustment instead', TG_OP;
END $$;

CREATE TRIGGER ledger_hash BEFORE INSERT ON app.hours_ledger
  FOR EACH ROW EXECUTE FUNCTION app.ledger_before_insert();
CREATE TRIGGER ledger_no_update BEFORE UPDATE OR DELETE ON app.hours_ledger
  FOR EACH ROW EXECUTE FUNCTION app.reject_mutation();
CREATE TRIGGER ledger_no_truncate BEFORE TRUNCATE ON app.hours_ledger
  FOR EACH STATEMENT EXECUTE FUNCTION app.reject_mutation();

-- Recompute the chain; returns the first broken seq or NULL if intact.
CREATE OR REPLACE FUNCTION app.verify_ledger(p_tenant uuid) RETURNS bigint
LANGUAGE plpgsql STABLE AS $$
DECLARE e app.hours_ledger; prev bytea := '\x00'::bytea; expected bigint := 1;
BEGIN
  FOR e IN SELECT * FROM app.hours_ledger WHERE tenant_id = p_tenant ORDER BY seq LOOP
    IF e.seq <> expected OR e.prev_hash <> prev
       OR e.hash <> sha256(prev || app.ledger_payload(e)) THEN
      RETURN e.seq;
    END IF;
    prev := e.hash; expected := expected + 1;
  END LOOP;
  RETURN NULL;
END $$;

-- Effective hours = usage + approved adjustments (what billing may rate).
CREATE VIEW app.effective_usage WITH (security_invoker = true) AS
SELECT u.tenant_id, u.entry_id, u.asset_id, u.period,
       u.productive_h + coalesce(sum(a.productive_h) FILTER (WHERE ap.entry_id IS NOT NULL), 0)
         AS productive_h,
       u.idle_h + coalesce(sum(a.idle_h) FILTER (WHERE ap.entry_id IS NOT NULL), 0) AS idle_h,
       array_agg(a.entry_id) FILTER (WHERE ap.entry_id IS NOT NULL) AS approved_adjustments
  FROM app.hours_ledger u
  LEFT JOIN app.hours_ledger a  ON a.references_entry = u.entry_id AND a.kind = 'adjustment'
  LEFT JOIN app.hours_ledger ap ON ap.references_entry = a.entry_id AND ap.kind = 'approval'
 WHERE u.kind = 'usage'
 GROUP BY u.tenant_id, u.entry_id, u.asset_id, u.period, u.productive_h, u.idle_h;

-- ------------------------------------------------------------------ rentals and invoices
CREATE TABLE app.rental_contract (
  contract_id   uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id     uuid NOT NULL REFERENCES app.tenant,
  direction     text NOT NULL CHECK (direction IN ('rented_in','rented_out')),
  counterparty  text NOT NULL,              -- supplier or customer name
  customer_id   uuid REFERENCES app.customer,
  asset_id      uuid NOT NULL REFERENCES app.asset,
  project_id    uuid REFERENCES app.project,
  reference     text NOT NULL,
  on_hire       date NOT NULL,
  planned_return date,
  off_hire      date,
  rate_card     jsonb NOT NULL,             -- fleetcore.billing.RateCard as JSON
  not_to_exceed numeric(14,2),
  hour_limit    numeric(10,2),
  currency      char(3) NOT NULL,
  UNIQUE (tenant_id, reference),
  CHECK (direction <> 'rented_out' OR customer_id IS NOT NULL)
);

CREATE TABLE app.invoice (
  invoice_id    uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id     uuid NOT NULL REFERENCES app.tenant,
  customer_id   uuid REFERENCES app.customer,
  contract_id   uuid REFERENCES app.rental_contract,
  kind          text NOT NULL CHECK (kind IN ('rental','subscription','chargeback')),
  number        text NOT NULL,
  period        daterange NOT NULL,
  status        text NOT NULL DEFAULT 'draft' CHECK (status IN
                ('draft','approved','issued','paid','disputed','void')),
  currency      char(3) NOT NULL,
  total         numeric(14,2) NOT NULL DEFAULT 0,
  rating_version text NOT NULL,             -- code version that produced the lines
  UNIQUE (tenant_id, number)
);

CREATE TABLE app.invoice_line (
  invoice_id    uuid NOT NULL REFERENCES app.invoice ON DELETE CASCADE,
  line_no       int NOT NULL,
  tenant_id     uuid NOT NULL,
  day           date,
  kind          text NOT NULL,
  description   text NOT NULL,
  quantity      numeric(10,3) NOT NULL,
  unit          text NOT NULL,
  unit_price    numeric(14,2) NOT NULL,
  amount        numeric(14,2) NOT NULL,
  adjusts       int[] NOT NULL DEFAULT '{}',
  cost_code_id  uuid REFERENCES app.cost_code,
  PRIMARY KEY (invoice_id, line_no)
);

-- Every rated line links to the ledger entries that justify it.
CREATE TABLE app.invoice_line_evidence (
  invoice_id    uuid NOT NULL,
  line_no       int NOT NULL,
  tenant_id     uuid NOT NULL,
  entry_id      uuid NOT NULL REFERENCES app.hours_ledger (entry_id),
  PRIMARY KEY (invoice_id, line_no, entry_id),
  FOREIGN KEY (invoice_id, line_no) REFERENCES app.invoice_line ON DELETE CASCADE
);

CREATE TABLE app.supplier_invoice_line (
  supplier_line_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id     uuid NOT NULL REFERENCES app.tenant,
  contract_id   uuid NOT NULL REFERENCES app.rental_contract,
  supplier_ref  text NOT NULL,
  day           date NOT NULL,
  kind          text NOT NULL,
  hours         numeric(10,3) NOT NULL,
  unit_price    numeric(14,2) NOT NULL,
  amount        numeric(14,2) NOT NULL,
  finding       text,                       -- set by reconciliation
  disputed_amount numeric(14,2)
);

-- ------------------------------------------------------------------ logistics
CREATE TABLE app.delivery (
  delivery_id   uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id     uuid NOT NULL REFERENCES app.tenant,
  customer_id   uuid REFERENCES app.customer,
  project_id    uuid REFERENCES app.project,
  vehicle_asset_id uuid REFERENCES app.asset,
  material      text NOT NULL,
  quantity      numeric(12,3) NOT NULL,
  unit          text NOT NULL,
  status        text NOT NULL DEFAULT 'planned' CHECK (status IN
                ('planned','dispatched','en_route','arrived','accepted','rejected')),
  eta           timestamptz,
  deadline      timestamptz,                -- e.g. concrete discharge limit
  route_plan    geography(LineString, 4326)
);

CREATE TABLE app.proof_of_delivery (
  pod_id        uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id     uuid NOT NULL REFERENCES app.tenant,
  delivery_id   uuid NOT NULL REFERENCES app.delivery,
  received_qty  numeric(12,3),
  photo_keys    text[] NOT NULL DEFAULT '{}',   -- object-storage keys, never public URLs
  signature_key text,
  captured_at   timestamptz NOT NULL,
  captured_geom geography(Point, 4326),
  client_uuid   uuid NOT NULL UNIQUE           -- idempotent offline sync from the mobile app
);

-- ------------------------------------------------------------------ alerts
CREATE TABLE app.alert_rule (
  rule_id       text NOT NULL,
  tenant_id     uuid NOT NULL REFERENCES app.tenant,
  version       int NOT NULL DEFAULT 1,
  enabled       boolean NOT NULL DEFAULT true,
  definition    jsonb NOT NULL,             -- fleetcore.alerts.Rule as JSON (no-code builder)
  PRIMARY KEY (tenant_id, rule_id, version)
);

CREATE TABLE app.alert (
  alert_id      uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id     uuid NOT NULL REFERENCES app.tenant,
  rule_id       text NOT NULL,
  dedup_key     text NOT NULL,
  group_id      uuid NOT NULL,
  severity      text NOT NULL CHECK (severity IN ('critical','high','info')),
  status        text NOT NULL CHECK (status IN ('open','acked','snoozed','resolved')),
  asset_id      uuid REFERENCES app.asset,
  first_seen    timestamptz NOT NULL,
  last_seen     timestamptz NOT NULL,
  occurrences   int NOT NULL DEFAULT 1,
  explanation   text NOT NULL,
  estimated_cost numeric(14,2),
  recommended_action text NOT NULL,
  assignee      uuid REFERENCES app.user_account,
  snoozed_until timestamptz,
  escalation_level smallint NOT NULL DEFAULT 0
);
-- at most one active alert per dedup key
CREATE UNIQUE INDEX alert_active_dedup ON app.alert (tenant_id, dedup_key)
  WHERE status <> 'resolved';

CREATE TABLE app.alert_event (            -- audit history: append-only like the ledger
  alert_id      uuid NOT NULL REFERENCES app.alert,
  tenant_id     uuid NOT NULL,
  at            timestamptz NOT NULL DEFAULT now(),
  action        text NOT NULL,
  actor         text NOT NULL,
  note          text NOT NULL DEFAULT ''
);
CREATE TRIGGER alert_event_append_only BEFORE UPDATE OR DELETE ON app.alert_event
  FOR EACH ROW EXECUTE FUNCTION app.reject_mutation();

CREATE TABLE app.notification_outbox (
  idempotency_key text PRIMARY KEY,
  tenant_id     uuid NOT NULL,
  alert_id      uuid NOT NULL REFERENCES app.alert,
  channel       text NOT NULL CHECK (channel IN ('push','sms','email','voice','webhook')),
  recipient     uuid NOT NULL REFERENCES app.user_account,
  attempts      smallint NOT NULL DEFAULT 0,
  status        text NOT NULL DEFAULT 'pending' CHECK (status IN
                ('pending','sent','delivered','failed','dead_letter')),
  next_attempt_at timestamptz NOT NULL DEFAULT now(),
  receipt       jsonb
);

-- ------------------------------------------------------------------ row-level security
DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY[
    'tenant','customer','user_account','project','site','cost_code','asset','device','operator',
    'certification','assignment','maintenance_window','hours_ledger','rental_contract','invoice','invoice_line',
    'invoice_line_evidence','supplier_invoice_line','delivery','proof_of_delivery',
    'alert_rule','alert','alert_event','notification_outbox']
  LOOP
    EXECUTE format('ALTER TABLE app.%I ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('ALTER TABLE app.%I FORCE ROW LEVEL SECURITY', t);
    EXECUTE format(
      'CREATE POLICY tenant_isolation ON app.%I AS RESTRICTIVE
         USING (tenant_id = app.current_tenant())
         WITH CHECK (tenant_id = app.current_tenant())', t);
    EXECUTE format('CREATE POLICY tenant_access ON app.%I USING (true)', t);
  END LOOP;
END $$;

-- Customers (app.customer_id set) see only their own deliveries, invoices and contracts.
CREATE POLICY customer_scope ON app.delivery AS RESTRICTIVE
  USING (app.current_customer() IS NULL OR customer_id = app.current_customer());
CREATE POLICY customer_scope ON app.invoice AS RESTRICTIVE
  USING (app.current_customer() IS NULL OR customer_id = app.current_customer());
CREATE POLICY customer_scope ON app.rental_contract AS RESTRICTIVE
  USING (app.current_customer() IS NULL OR customer_id = app.current_customer());

GRANT USAGE ON SCHEMA app TO fleet_app;
GRANT SELECT ON ALL TABLES IN SCHEMA app TO fleet_app;
GRANT INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA app TO fleet_app;
REVOKE UPDATE, DELETE, TRUNCATE ON app.hours_ledger, app.alert_event FROM fleet_app;
REVOKE INSERT, UPDATE, DELETE ON app.tenant, app.asset_class FROM fleet_app;
GRANT EXECUTE ON ALL FUNCTIONS IN SCHEMA app TO fleet_app;

-- ------------------------------------------------------------------ telemetry access
REVOKE ALL ON app.position, app.signal, app.engine_state_interval FROM fleet_app;
GRANT USAGE ON SCHEMA app TO fleet_ingest;
GRANT INSERT ON app.position, app.signal, app.engine_state_interval TO fleet_ingest;
GRANT SELECT ON app.device TO fleet_ingest;

CREATE VIEW app.position_v WITH (security_barrier = true) AS
  SELECT * FROM app.position WHERE tenant_id = app.current_tenant();
CREATE VIEW app.signal_v WITH (security_barrier = true) AS
  SELECT * FROM app.signal WHERE tenant_id = app.current_tenant();
CREATE VIEW app.engine_state_interval_v WITH (security_barrier = true) AS
  SELECT * FROM app.engine_state_interval WHERE tenant_id = app.current_tenant();
GRANT SELECT ON app.position_v, app.signal_v, app.engine_state_interval_v TO fleet_app;

-- ------------------------------------------------------------------ telemetry lifecycle
-- Daily utilisation rollup for dashboards (continuous aggregate, refreshed incrementally).
CREATE MATERIALIZED VIEW app.daily_engine_hours
WITH (timescaledb.continuous) AS
SELECT tenant_id, asset_id,
       time_bucket(interval '1 day', started_at) AS day,
       sum(extract(epoch FROM ended_at - started_at)) FILTER (WHERE state = 'productive') / 3600
         AS productive_h,
       sum(extract(epoch FROM ended_at - started_at)) FILTER (WHERE state = 'idle') / 3600
         AS idle_h
  FROM app.engine_state_interval
 GROUP BY tenant_id, asset_id, day
WITH NO DATA;
REVOKE ALL ON app.daily_engine_hours FROM fleet_app;
CREATE VIEW app.daily_engine_hours_v WITH (security_barrier = true) AS
  SELECT * FROM app.daily_engine_hours WHERE tenant_id = app.current_tenant();
GRANT SELECT ON app.daily_engine_hours_v TO fleet_app;
SELECT add_continuous_aggregate_policy('app.daily_engine_hours',
  start_offset => interval '3 days', end_offset => interval '1 hour',
  schedule_interval => interval '30 minutes');

-- Compress telemetry after 7 days, segmented for per-asset scans (typically >90% smaller).
ALTER TABLE app.position SET (timescaledb.compress, timescaledb.compress_segmentby = 'asset_id');
SELECT add_compression_policy('app.position', interval '7 days');
ALTER TABLE app.signal SET (timescaledb.compress, timescaledb.compress_segmentby = 'asset_id, param');
SELECT add_compression_policy('app.signal', interval '7 days');

-- Retention: raw positions 13 months; signals 25 months (warranty / dispute window).
SELECT add_retention_policy('app.position', interval '13 months');
SELECT add_retention_policy('app.signal', interval '25 months');
